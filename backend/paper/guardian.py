"""User LaunchAgent supervisor. Only manages its own paper monitor child."""
import fcntl
import json
import os
from pathlib import Path
import signal
import subprocess
import sys
import time

ROOT = Path.home() / "Desktop" / "Autoxtrade-M5" / "Monitor"


def notify(message):
    print(time.strftime("%Y-%m-%d %H:%M:%S"),message,flush=True)
    if sys.platform == "darwin":
        try:
            subprocess.run(["/usr/bin/osascript","-e",'on run argv','-e',
                            'display notification (item 1 of argv) with title "AutoXTrade"',
                            '-e','end run',message], timeout=8,check=False)
        except (OSError,subprocess.TimeoutExpired):
            pass


def health(data):
    errors = sorted(pair for pair, row in data.items() if row[0].startswith("Pausa"))
    missing = sorted(pair for pair,row in data.items() if row[1]=="missing")
    if errors:
        return "Verifique MT5, sessão e DWX · " + ", ".join(errors)
    if missing:
        return "Agenda atrasada · " + ", ".join(missing)
    return ""


def stop(child):
    if child.poll() is None:
        child.terminate()
        try:
            child.wait(timeout=15)
        except subprocess.TimeoutExpired:
            child.kill()
            child.wait()


def main(login):
    if not login.isdecimal():
        raise ValueError("Login inválido")
    root=ROOT/login
    root.mkdir(parents=True,exist_ok=True)
    with (root/"monitor.lock").open("a") as lock:
        try:
            fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
        except BlockingIOError:
            print("Aguardando liberação do monitor",flush=True)
            return
    def exit_now(*_):
        raise SystemExit()
    signal.signal(signal.SIGTERM,exit_now)
    signal.signal(signal.SIGINT,exit_now)
    started=time.time()
    child=subprocess.Popen([sys.executable,"-u","-m","paper.demo_monitor","--background","--demo",login])
    previous=""
    try:
        while child.poll() is None:
            time.sleep(15)
            try:
                pulse=(root/"heartbeat").stat().st_mtime
            except FileNotFoundError:
                pulse=started
            if time.time()-max(pulse,started)>600:
                notify("Monitor sem resposta há 10 minutos. Reiniciando.")
                return
            status=root/"saude.json"
            if status.exists() and status.stat().st_mtime>=started:
                problem=health(json.loads(status.read_bytes()))
                if problem!=previous:
                    notify(problem or "Recebimento de dados normalizado")
                    previous=problem
        if child.returncode:
            notify("Monitor encerrou com código "+str(child.returncode)+". Nova tentativa em breve.")
    finally:
        stop(child)


if __name__=="__main__":
    main(sys.argv[1])
