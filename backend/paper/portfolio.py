"""One shared balance per experiment. All candidates precede account sizing."""
from paper.small_account import Costs, size


def simulate(paths, initial, step, costs, live=False):
    balance = peak = float(initial)
    busy = None
    drawdown = 0.
    rejected = conflicts = wins = 0
    log = []
    position = None
    for path in sorted(paths, key=lambda p: (p["entry"], p["symbol"])):
        if busy is not None and path["entry"] <= busy:
            conflicts += 1
            continue
        units = size(balance, path["price"], path["risk"], step, costs)
        if not units:
            rejected += 1
            continue
        busy = path["exit"]
        pnl = units * costs.fx * path["profit"]
        record = dict(path, units=units, pnl=pnl, risk_brl=units * costs.fx * path["risk"])
        if live and path["reason"] == "fim":
            position = record
            break
        balance += pnl
        wins += int(pnl > 0)
        peak = max(peak, balance)
        drawdown = max(drawdown, 100*(peak-balance)/peak)
        log.append(dict(record, balance=balance))
    return dict(initial=initial, step=step, balance=balance, profit=balance-initial,
                drawdown=drawdown, count=len(log), wins=wins, rejected=rejected,
                conflicts=conflicts, position=position), log


def convert(symbol, paths):
    return [dict(symbol=symbol, entry=str(t["entrada"])[:16], exit=str(t["saida"])[:16],
                 price=t["preco"], risk=t["risco_unitario"], side=t["lado"],
                 profit=t["resultado_unitario"], reason=t["motivo"]) for t in paths]


def shared(state):
    pairs = sorted(state)
    if not pairs or any(not s.get("pool") or s.get("restart") or
                        s["status"].startswith("Pausa") for s in state.values()):
        return {"status":"Aguardando atualização de todos os pares"}
    stamps = {s["vela"] for s in state.values()}
    if len(stamps)!=1:
        return {"status":"Aguardando a mesma vela M5 em todos os pares"}
    start = max(s["inicio"] for s in state.values())
    rows = []
    for profile in state[pairs[0]]["pool"]:
        paths = [t for s in state.values() for t in s["pool"][profile] if t["entry"] >= start]
        for initial in (100,200,500,1000):
            for step in (10,100,1000):
                summary, ledger = simulate(paths, initial, step, Costs(), True)
                rows.append(dict(summary, profile=profile, ledger=ledger))
    return dict(status="Simulação", pairs=pairs, start=start, stamp=next(iter(stamps)), rows=rows)
