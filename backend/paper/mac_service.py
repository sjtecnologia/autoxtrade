"""Install/remove the demo monitor as a per-user login job."""
import argparse
import fcntl
import os
from pathlib import Path
import plistlib
import subprocess
import sys
import time
from urllib.request import urlopen
import json

from paper.guardian import ROOT


def config(login, backend, logs):
    return dict(Label="br.autoxtrade.demo."+login, WorkingDirectory=str(backend),
                ProgramArguments=["/usr/bin/caffeinate","-i",str(backend/".venv-tools/bin/uv"),
                                  "run","--offline","--no-project","--python","3.12",
                                  "--with","pandas==2.3.3","--with","pandas-ta==0.4.71b0",
                                  "python","-u","-m","paper.guardian",login],
                RunAtLoad=True,KeepAlive=True,ThrottleInterval=45,
                StandardOutPath=str(logs/"monitor.log"),StandardErrorPath=str(logs/"erros.log"))


def main():
    parser=argparse.ArgumentParser()
    parser.add_argument("login")
    parser.add_argument("--remove",action="store_true")
    args=parser.parse_args()
    if sys.platform!="darwin" or not args.login.isdecimal():
        parser.error("Use macOS e o número da demonstração.")
    login=args.login
    backend=Path(__file__).resolve().parents[1]
    logs=Path.home()/"Library/Logs/AutoxTrade"/login
    logs.mkdir(parents=True,exist_ok=True)
    cfg=config(login,backend,logs)
    plist=Path.home()/"Library/LaunchAgents"/(cfg["Label"]+".plist")
    plist.parent.mkdir(parents=True,exist_ok=True)
    target="gui/"+str(os.getuid())
    service=target+"/"+cfg["Label"]
    def running():
        return subprocess.run(["launchctl","print",service],capture_output=True).returncode==0
    if plist.exists() and plistlib.loads(plist.read_bytes()).get("Label")!=cfg["Label"]:
        parser.error("Arquivo de outro serviço preservado.")
    if running():
        subprocess.run(["launchctl","bootout",service],check=True)
    if args.remove:
        plist.unlink(missing_ok=True)
        print("Inicialização automática removida. Histórico mantido.")
        return
    root=ROOT/login
    root.mkdir(parents=True,exist_ok=True)
    with (root/"monitor.lock").open("a") as lock:
        for _ in range(15):
            try:
                fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
                break
            except BlockingIOError:
                time.sleep(1)
        else:
            parser.error("Encerre a instância manual com Ctrl+C e repita.")
    if not (backend/".venv-tools/bin/uv").exists():
        parser.error("uv ausente")
    plist.write_bytes(plistlib.dumps(cfg))
    started=time.time()
    subprocess.run(["launchctl","bootstrap",target,str(plist)],check=True)
    for _ in range(60):
        time.sleep(1)
        try:
            with urlopen("http://127.0.0.1:8766/banca",timeout=2) as response:
                result=json.load(response)
            if running() and (root/"heartbeat").stat().st_mtime>=started:
                print("Supervisor ativo. Painel em http://127.0.0.1:8766",result["status"])
                subprocess.run(["open","http://127.0.0.1:8766"],check=False)
                return
        except (OSError,ValueError):
            pass
    raise SystemExit(f"Serviço registrado, inicialização não confirmada. Verifique {logs}/erros.log e permissões de Documentos e Mesa.")


if __name__=="__main__":
    main()
