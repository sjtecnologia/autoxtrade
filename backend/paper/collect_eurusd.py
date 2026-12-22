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


class HistoryUnavailable(RuntimeError):
    pass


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
    cause = "nenhuma resposta nova"
    for _ in range(120):
        time.sleep(0.5)
        try:
            if slot.exists() or source.stat().st_mtime_ns == previous:
                continue
            reply = json.loads(source.read_bytes())
            if key not in reply:
                cause = "resposta de outro par ou período gráfico"
                continue
            rows = reply[key]
            if not isinstance(rows, dict) or not rows:
                cause = "resposta vazia"
                continue
            cause = f"intervalo recebido de {min(rows)} a {max(rows)}"
            if rows and min(rows) >= start.strftime("%Y.%m.%d") and max(rows) <= end.strftime("%Y.%m.%d %H:%M"):
                if str(json.loads((folder/"DWX_Orders.txt").read_bytes())["account_info"]["number"])!=login:
                    raise RuntimeError("Conta alterada durante a leitura")
                return rows
        except (OSError, ValueError, KeyError):
            continue
    if slot.exists():
        raise RuntimeError("MT5 não recolheu o pedido. Confira a aba Experts e o DWX. Pedido preservado.")
    raise HistoryUnavailable(f"{symbol} de {start:%Y-%m-%d} a {end:%Y-%m-%d} · {cause}")


def month(folder, login, start, end, symbol):
    """Request one full month, then retry using smaller date intervals."""
    def collect(left, right):
        data = request(folder, login, left, right, symbol)
        lo, hi = (x.strftime("%Y.%m.%d %H:%M") for x in (left, right))
        return {k:v for k,v in data.items() if lo <= k < hi}

    try:
        rows = collect(start, end)
        if len(rows) >= 4500:
            return rows
        print(f"{symbol} {start:%Y-%m} · somente {len(rows)} velas", flush=True)
    except HistoryUnavailable as error:
        print(error, flush=True)
    print("Repetindo o mês em blocos menores", flush=True)
    rows = {}
    # Seven-day intervals, with the remainder included in the final block.
    left = start
    while left < end:
        right = left + timedelta(days=7) if (end-left).days >= 14 else end
        for attempt in range(2):
            try:
                block = collect(left, right)
                if not block:
                    raise HistoryUnavailable("Bloco sem velas")
                break
            except HistoryUnavailable:
                if attempt:
                    raise
                time.sleep(2)
        rows.update(block)
        print(f"  {left:%d/%m} até {right:%d/%m} · {len(block)} velas", flush=True)
        left = right
    if len(rows) < 4500:
        raise HistoryUnavailable(f"{symbol} {start:%Y-%m} · {len(rows)} velas após novas tentativas")
    return rows


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--demo", required=True)
    parser.add_argument("--folder", type=Path, default=DWX)
    parser.add_argument("--symbol", choices=sorted(set(SYMBOLS + USD_PAIRS)), default="EURUSD")
    parser.add_argument("--forward", action="store_true",
                        help="Acrescenta dados até o último dia UTC completo para teste posterior")
    parser.add_argument("--years", type=int, choices=(1,3,4,5), default=1)
    parser.add_argument("--stop-on-missing",action="store_true",help="Interrompe após esgotar as tentativas do primeiro mês ausente")
    args = parser.parse_args()
    if args.forward and args.years != 1:
        parser.error("Use uma janela fixa ou --forward")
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
    bounds = [datetime(2026-args.years, 12, 1, tzinfo=timezone.utc)]
    for _ in range(12*args.years):
        bounds.append((bounds[-1]+timedelta(days=32)).replace(day=1))
    if args.forward:
        cutoff = datetime.now(timezone.utc).replace(hour=0, minute=0, second=0, microsecond=0)
        while bounds[-1] < cutoff:
            following = (bounds[-1] + timedelta(days=32)).replace(day=1)
            bounds.append(min(following, cutoff))
    merged = {}
    missing = []
    for start, end in zip(bounds, bounds[1:]):
        partial = end.day != 1
        path = archive / (f"{start:%Y-%m}-ate-{end:%d}.json" if partial else f"{start:%Y-%m}.json")
        if path.exists():
            rows = json.loads(path.read_bytes())[key]
        else:
            try:
                fetch = request if partial else month
                rows = fetch(args.folder, args.demo, start, end, args.symbol)
            except HistoryUnavailable as error:
                missing.append(start.strftime("%Y-%m"))
                print("Mês pendente ·", error, flush=True)
                if args.stop_on_missing:
                    break
                continue
            with tempfile.NamedTemporaryFile(dir=archive, delete=False) as tmp:
                tmp.write(json.dumps({key: rows}).encode())
            os.replace(tmp.name, path)
        merged.update(rows)
        print(start.strftime("%Y-%m"), len(rows), flush=True)
    if missing:
        print(args.symbol, "· faltam", ", ".join(missing), "· meses completos preservados.")
        raise SystemExit(3)
    suffix = "continuo" if args.forward else "anual"
    if args.years > 1:
        suffix = f"{args.years}anos"
    output = archive / f"{key}_{suffix}.txt"
    with tempfile.NamedTemporaryFile(dir=archive, delete=False) as tmp:
        tmp.write(json.dumps({key: merged}).encode())
    os.replace(tmp.name, output)
    print(output)


if __name__ == "__main__":
    main()
