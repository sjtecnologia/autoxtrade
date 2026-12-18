"""DWX market data only. Quotes never feed the paper execution model."""
import json
import fcntl
import os
import re
import secrets
import tempfile
import time

from paper.collect_eurusd import USD_PAIRS


def active(folder, login):
    info = json.loads((folder / "DWX_Orders.txt").read_bytes())
    return str(info["account_info"]["number"]) == login


def subscribe(folder, login, symbols):
    with (folder/"Autoxtrade.history.lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        return send_subscription(folder, login, symbols)


def send_subscription(folder, login, symbols):
    if not active(folder, login) or any(folder.glob("DWX_Commands_*.txt")):
        return False
    source = folder / "DWX_Market_Data.txt"
    existing = json.loads(source.read_bytes()) if source.exists() else {}
    if not isinstance(existing, dict) or any(s not in USD_PAIRS for s in symbols):
        raise ValueError("Assinatura inválida")
    merged = list(dict.fromkeys([*existing, *symbols]))
    if not all(re.fullmatch(r"[a-zA-Z0-9_.#-]{1,64}", s) for s in merged):
        raise ValueError("Assinatura anterior preservada")
    number = secrets.randbelow(2_000_000_000) + 1
    cmd = f"<:{number}|SUBSCRIBE_SYMBOLS|{','.join(merged)}:>"
    with tempfile.NamedTemporaryFile(dir=folder) as tmp:
        tmp.write(cmd.encode("ascii"))
        tmp.flush()
        os.link(tmp.name, folder / "DWX_Commands_0.txt")
    return True


def quotes(folder, login, symbols):
    try:
        if not login or not active(folder, login):
            return {}
        path = folder / "DWX_Market_Data.txt"
        modified = path.stat().st_mtime
        payload = json.loads(path.read_bytes())
        age = time.time() - modified
        if not isinstance(payload, dict) or not 0 <= age <= 10:
            return {}
        result = {}
        for symbol in symbols:
            try:
                row = payload[symbol]
                bid, ask = float(row["bid"]), float(row["ask"])
                if 0 < bid <= ask < 100:
                    result[symbol] = dict(bid=bid, ask=ask, age=round(age, 1))
            except (KeyError, ValueError, TypeError, OverflowError):
                continue
        return result
    except (OSError, KeyError, TypeError, ValueError):
        return {}
