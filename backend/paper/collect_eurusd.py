"""Request only M5 history for supported USD pairs from the local demo DWX server."""
import argparse
import fcntl
from datetime import datetime, timezone, timedelta
import json
import os
from pathlib import Path
import secrets
import tempfile
import time

DWX = Path.home() / "Library/Application Support/net.metaquotes.wine.metatrader5/drive_c/Program Files/MetaTrader 5/MQL5/Files/DWX"
USD_PAIRS = ("EURUSD.sd", "GBPUSD.sd", "AUDUSD.sd", "NZDUSD.sd")
SYMBOLS = ("EURUSD", "EURUSD.sd", "EURUSD.x")


def request(folder, login, start, end, symbol="EURUSD"):
    # Serialize the single DWX history response slot across both processes.
    with (folder/"Autoxtrade.history.lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        return read_history(folder,login,start,end,symbol)


def read_history(folder,login,start,end,symbol):
    if symbol not in SYMBOLS + USD_PAIRS:
        raise ValueError("Símbolo desconhecido")
    orders = json.loads((folder / "DWX_Orders.txt").read_bytes())
    if str(orders["account_info"]["number"]) != login:
        raise RuntimeError("Confira o número da demo no MT5.")
    for _ in range(20):
        if not any(folder.glob("DWX_Commands_*.txt")):
            break
        time.sleep(.1)
    if any(folder.glob("DWX_Commands_*.txt")):
        raise RuntimeError("Pedido DWX pendente. Aguarde e tente novamente.")
    key = f"{symbol}_M5"
    source = folder / "DWX_Historic_Data.txt"
    previous = source.stat().st_mtime_ns if source.exists() else None
    command_id = secrets.randbelow(2_000_000_000) + 1
    command = f"<:{command_id}|GET_HISTORIC_DATA|{symbol},M5,{int(start.timestamp())},{int(end.timestamp())}:>"
    slot = folder / "DWX_Commands_0.txt"
    with tempfile.NamedTemporaryFile(dir=folder) as tmp:
        tmp.write(command.encode("ascii"))
        tmp.flush()
        os.link(tmp.name, slot)
    for _ in range(120):
        time.sleep(0.5)
        try:
            if slot.exists() or source.stat().st_mtime_ns == previous:
                continue
            rows = json.loads(source.read_bytes())[key]
            if rows and min(rows) >= start.strftime("%Y.%m.%d") and max(rows) <= end.strftime("%Y.%m.%d %H:%M"):
                if str(json.loads((folder/"DWX_Orders.txt").read_bytes())["account_info"]["number"])!=login:
                    raise RuntimeError("Conta alterada durante a leitura")
                return rows
        except (OSError, ValueError, KeyError):
            continue
    raise RuntimeError(f"Sem histórico de {start:%Y-%m}. Confira DWX, Experts e o limite de barras do MT5.")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--demo", required=True)
    parser.add_argument("--folder", type=Path, default=DWX)
    parser.add_argument("--symbol", choices=sorted(set(SYMBOLS + USD_PAIRS)), default="EURUSD")
    parser.add_argument("--forward", action="store_true",
                        help="Acrescenta dados até o último dia UTC completo para teste posterior")
    args = parser.parse_args()
    key = f"{args.symbol}_M5"
    if not (args.folder / "DWX_Orders.txt").is_file():
        parser.error("Abra o MT5 com DWX_Server_MT5 na demo.")
    archive = Path.home() / "Desktop" / "Autoxtrade-M5"
    if args.symbol != "EURUSD":
        archive = archive / args.symbol
    archive.mkdir(parents=True, exist_ok=True)
    source = args.folder / "DWX_Historic_Data.txt"
    if source.exists():
        with tempfile.NamedTemporaryFile(dir=archive, prefix="anterior-", delete=False) as backup:
            backup.write(source.read_bytes())
    # Encode server wall times directly, as expected by MQL CopyRates.
    bounds = [datetime(2025, 12, 1, tzinfo=timezone.utc)]
    bounds.extend(datetime(2026, month, 1, tzinfo=timezone.utc) for month in range(1, 13))
    if args.forward:
        cutoff = datetime.now(timezone.utc).replace(hour=0, minute=0, second=0, microsecond=0)
        while bounds[-1] < cutoff:
            following = (bounds[-1] + timedelta(days=32)).replace(day=1)
            bounds.append(min(following, cutoff))
    merged = {}
    for start, end in zip(bounds, bounds[1:]):
        partial = end.day != 1
        path = archive / (f"{start:%Y-%m}-ate-{end:%d}.json" if partial else f"{start:%Y-%m}.json")
        if path.exists():
            rows = json.loads(path.read_bytes())[key]
        else:
            rows = request(args.folder, args.demo, start, end, args.symbol)
            if not partial and len(rows) < 4500:
                raise RuntimeError(f"{start:%Y-%m}: histórico incompleto. Confira o limite de barras do MT5.")
            with tempfile.NamedTemporaryFile(dir=archive, delete=False) as tmp:
                tmp.write(json.dumps({key: rows}).encode())
            os.replace(tmp.name, path)
        merged.update(rows)
        print(start.strftime("%Y-%m"), len(rows), flush=True)
    suffix = "continuo" if args.forward else "anual"
    output = archive / f"{key}_{suffix}.txt"
    with tempfile.NamedTemporaryFile(dir=archive, delete=False) as tmp:
        tmp.write(json.dumps({key: merged}).encode())
    os.replace(tmp.name, output)
    print(output)


if __name__ == "__main__":
    main()
