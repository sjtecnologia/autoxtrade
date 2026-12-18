"""Localhost-only paper monitor. Only requests quotes and M5 history."""
import argparse
import csv
from datetime import datetime, timedelta, timezone
import fcntl
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import io
import json
import os
from pathlib import Path
import tempfile
import threading
import time
import webbrowser

import pandas as pd

from paper.collect_eurusd import DWX, USD_PAIRS, request
from paper.eurusd_lab import load_m5
from paper.live_quotes import quotes, subscribe
from paper.small_account import Costs, compare
from paper.variants import Schedule
from paper.portfolio import shared

PAGE = Path(__file__).with_name("demo_monitor.html")
ARCHIVE = Path.home() / "Desktop" / "Autoxtrade-M5" / "Monitor"


def save(path, content):
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as stream:
        stream.write(content)
    os.replace(stream.name, path)


def accounts(summary, ledger, live):
    result = []
    for row in summary.to_dict("records"):
        trades = []
        if not ledger.empty:
            match = ((ledger.perfil == row["perfil"]) & (ledger.inicial == row["inicial"])
                     & (ledger.passo == row["passo"]) & (ledger.simbolo == row["simbolo"]))
            for trade in ledger[match].itertuples():
                trades.append(dict(start=str(trade.entrada)[:16], end=str(trade.saida)[:16],
                                   side=trade.lado, units=trade.unidades, price=trade.preco,
                                   stop=getattr(trade, "initial_stop", None),
                                   current_stop=getattr(trade, "final_stop", None),
                                   target=getattr(trade, "target", None),
                                   reason=trade.motivo, pnl=trade.pnl_brl))
        position = None
        if live and trades and trades[-1]["reason"] == "fim":
            position = trades.pop()
        row["aberta"] = position
        row["trades"] = trades
        row["realizado"] = row["inicial"] + sum(t["pnl"] for t in trades)
        result.append(row)
    return result


def daily_csv(data):
    output = io.StringIO()
    writer = csv.writer(output, delimiter=";")
    writer.writerow(["Dia MT5", "Ativo", "Perfil", "Banca", "Passo", "Fechadas", "Ganhos BRL",
                     "Perdas BRL", "Resultado BRL", "Saldo realizado BRL"])
    for symbol, item in data.items():
        for account in item.get("accounts", []):
            by_day = {}
            for trade in account["trades"]:
                by_day.setdefault(trade["end"][:10], []).append(trade["pnl"])
            balance = account["inicial"]
            for day, amounts in sorted(by_day.items()):
                balance += sum(amounts)
                values = [sum(max(0, n) for n in amounts), sum(min(0, n) for n in amounts),
                          sum(amounts), balance]
                writer.writerow([day, symbol, account["perfil"], account["inicial"],
                                 account["passo"], len(amounts), *[f"{v:.2f}".replace(".", ",") for v in values]])
    return output.getvalue().encode("utf-8-sig")


def history(folder):
    summary = pd.read_csv(folder / "resumo.csv")
    ledger = pd.read_csv(folder / "operacoes.csv")
    return {symbol: dict(status="Histórico anual", accounts=accounts(group, ledger, False))
            for symbol, group in summary.groupby("simbolo")}


def merge_bars(previous, incoming):
    if len(incoming) < 2:
        raise ValueError("Aguardando histórico M5")
    current = max(incoming)
    if previous and current < max(previous):
        raise ValueError("Histórico atrasado")
    if previous and max(previous) not in incoming:
        raise ValueError("Falta a sobreposição com a última vela salva")
    # Freeze completed candles so that a revised quote cannot change settled trades.
    merged = previous.copy()
    max_stamp = max(previous) if previous else ""
    if previous:
        merged.pop(max(previous))
    for stamp, bar in incoming.items():
        if not previous or stamp >= max_stamp:
            merged[stamp] = bar
    return merged


def update(root, symbol, login, folder, swaps, last):
    path = root / f"{symbol}.json"
    key = symbol + "_M5"
    old = json.loads(path.read_bytes())[key] if path.exists() else {}
    now = datetime.now(timezone.utc)
    start = now - timedelta(days=16)
    if old:
        previous = datetime.strptime(max(old), "%Y.%m.%d %H:%M").replace(tzinfo=timezone.utc)
        start = min(now - timedelta(days=2), previous - timedelta(days=1))
    rows = request(folder, login, start, now + timedelta(days=1), symbol)
    orders = json.loads((folder / "DWX_Orders.txt").read_bytes())
    if str(orders["account_info"]["number"]) != login:
        raise RuntimeError("Conta alterada. Monitor em pausa.")
    merged = merge_bars(old, rows)
    latest = max(merged)
    if old and old[max(old)]["open"] != rows[max(old)]["open"]:
        raise ValueError("Abertura revisada pelo MT5. Confira o histórico.")
    if last.get("vela") == latest and last.get("accounts") and not last.get("restart"):
        return {**last, "status": "Aguardando nova vela M5", "checked": time.time()}
    with tempfile.NamedTemporaryFile(dir=root) as tmp:
        tmp.write(json.dumps({key: merged}).encode())
        tmp.flush()
        frame = load_m5(Path(tmp.name), symbol)
    current = pd.to_datetime(latest, format="%Y.%m.%d %H:%M")
    begin_file = root / f"{symbol}.inicio"
    begin = pd.Timestamp(begin_file.read_text()) if begin_file.exists() else current + pd.Timedelta(minutes=5)
    if frame.index.to_series().diff().max() > pd.Timedelta(days=5):
        raise ValueError("Histórico com lacuna superior a cinco dias")
    # Only the opening tick of the current candle is known at the decision boundary.
    # Its high/low and final close must never enter indicator calculations.
    price = float(merged[latest]["open"])
    if not 0 < price < 100:
        raise ValueError("Abertura inválida")
    costs = Costs(long_points=swaps[0], short_points=swaps[1])
    chart, pool = {}, {}
    schedule = Schedule(folder / f"AutoxAgenda_{login}.txt", symbol)
    summary, ledger = compare(frame, symbol, costs, begin, next_open=(current, price),
                              chart=chart, schedule=schedule, pool=pool)
    decisions = {period:[bar for bar in bars if bar["ready"]]
                 for period,bars in chart.items() if period!="5"}
    save(root / f"{symbol}.decisoes.json", json.dumps(dict(decisions=decisions, candidates=pool),
                                                     allow_nan=False).encode())
    chart = {period: bars[-180:] for period,bars in chart.items()}
    if not begin_file.exists():
        save(begin_file, str(begin).encode())
    save(path, json.dumps({key: merged}).encode())
    return dict(status="Atualizado", checked=time.time(), vela=latest, inicio=str(begin)[:16],
                price=price, chart=chart, pool=pool, news=schedule.status(current), accounts=accounts(summary, ledger, True))


def serve(state, port, folder=DWX, login=None):
    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def do_GET(self):
            if self.headers.get("Host") not in (f"127.0.0.1:{self.server.server_port}",
                                                f"localhost:{self.server.server_port}"):
                self.send_error(403)
                return
            if self.path == "/":
                payload, mime = PAGE.read_bytes(), "text/html; charset=utf-8"
            elif self.path == "/decision_chart.js":
                payload, mime = PAGE.with_name("decision_chart.js").read_bytes(), "text/javascript; charset=utf-8"
            elif self.path == "/quotes":
                payload = json.dumps(quotes(folder, login, state.keys()), allow_nan=False).encode()
                mime = "application/json"
            elif self.path == "/banca":
                payload = json.dumps(shared(state.copy()), allow_nan=False).encode()
                mime = "application/json"
            elif self.path == "/dados":
                payload, mime = json.dumps({k:{i:x for i,x in v.items() if i!="pool"} for k,v in state.copy().items()}, allow_nan=False).encode(), "application/json"
            elif self.path == "/diario.csv":
                payload, mime = daily_csv(state.copy()), "text/csv; charset=utf-8"
            else:
                self.send_error(404)
                return
            self.send_response(200)
            self.send_header("Content-Type", mime)
            self.send_header("Content-Length", str(len(payload)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(payload)

    server = ThreadingHTTPServer(("127.0.0.1", port), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return server


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--demo", required=True)
    parser.add_argument("--folder", type=Path, default=DWX)
    parser.add_argument("--port", type=int, default=8766)
    parser.add_argument("--symbols", choices=USD_PAIRS, nargs="+", default=USD_PAIRS)
    parser.add_argument("--swaps", type=Path)
    parser.add_argument("--background", action="store_true")
    args = parser.parse_args()
    if not args.demo.isdecimal():
        parser.error("Informe o login numérico da demo")
    swaps = {"EURUSD.sd": [-8.207, 4.327]}
    if args.swaps:
        swaps.update(json.loads(args.swaps.read_bytes()))
    root = ARCHIVE / args.demo
    root.mkdir(parents=True, exist_ok=True)
    lock = (root / "monitor.lock").open("a")
    try:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        print("Monitor já iniciado ou coleta anual em curso. Confira http://127.0.0.1:"+str(args.port))
        return
    state = {symbol: {"status": "Buscando velas M5"} for symbol in args.symbols}
    snapshot = root / "painel.json"
    if snapshot.exists():
        saved = json.loads(snapshot.read_bytes())
        for symbol in state.keys() & saved.keys():
            state[symbol] = {**saved[symbol], "status": "Restaurado · aguardando o MT5", "restart": True}
    source = args.folder / "DWX_Historic_Data.txt"
    if source.exists():
        with tempfile.NamedTemporaryFile(dir=root, prefix="anterior-", delete=False) as backup:
            backup.write(source.read_bytes())
    server = serve(state, args.port, args.folder, args.demo)
    url = f"http://127.0.0.1:{server.server_port}"
    print(url, flush=True)
    if not args.background:
        webbrowser.open(url)
    subscribed = False
    retry_at = 0
    activity = {}
    try:
        while True:
            if time.monotonic() >= retry_at and (not subscribed or not set(state).issubset(quotes(args.folder, args.demo, state))):
                retry_at = time.monotonic()+600
                try:
                    subscribed = subscribe(args.folder, args.demo, args.symbols)
                except (OSError, ValueError, KeyError, TypeError) as error:
                    print("Cotações indisponíveis", error, flush=True)
                if subscribed:
                    for _ in range(20):
                        if not (args.folder / "DWX_Commands_0.txt").exists():
                            break
                        time.sleep(0.1)
            for symbol in state:
                save(root / "heartbeat", str(time.time()).encode())
                try:
                    item = update(root, symbol, args.demo, args.folder, swaps.get(symbol, (0, 0)), state[symbol])
                    if symbol not in activity or activity[symbol][0] != item["vela"]:
                        activity[symbol] = (item["vela"], time.time())
                    if time.time()-activity[symbol][1] > 900:
                        item["status"] = "Pausa · M5 sem avanço há 15 min, confira sessão e conexão"
                    state[symbol] = {**item, "swap": swaps.get(symbol)}

                except (OSError, ValueError, RuntimeError, KeyError, TypeError) as error:
                    state[symbol] = {**state[symbol], "status": "Pausa · " + str(error)}
                    print(symbol, error, flush=True)
            save(root / "diario.csv", daily_csv(state))
            save(root / "painel.json", json.dumps(state, allow_nan=False).encode())
            joint=shared(state)
            if joint.get("rows"):
                save(root / "banca.json", json.dumps(joint, allow_nan=False).encode())
            save(root / "saude.json", json.dumps({k:[v["status"],v.get("news"),v.get("vela")] for k,v in state.items()}).encode())
            time.sleep(45)
    except KeyboardInterrupt:
        server.shutdown()
        server.server_close()


if __name__ == "__main__":
    main()
