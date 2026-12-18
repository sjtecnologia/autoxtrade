"""Offline DiDi experiments for USD-quoted FX. No broker adapter or order channel."""
from __future__ import annotations

import argparse
import json
import math
from dataclasses import dataclass
from pathlib import Path

import pandas as pd

from paper.collect_eurusd import USD_PAIRS
from paper.variants import VARIANTS, CALENDAR, Schedule, allowed, context, trail
from paper.eurusd_lab import aggregate, load_m5
from trading.didi_strategy import (
    _build_indicator_frame, evaluate_entry, evaluate_exit, evaluate_paper_stop_target,
)

PIP = 0.0001
PROFILES = {"H1": 60, "M30": 30, "MTF": 15, "MTF_horas": 15}


@dataclass(frozen=True)
class Costs:
    fx: float = 5.0
    leverage: int = 500
    risk: float = 0.01
    long_points: float = -8.207
    short_points: float = 4.327
    slip_pips: float = 0.1
    extra_pips: float = 0.0

    def __post_init__(self):
        if not all(math.isfinite(v) for v in vars(self).values()):
            raise ValueError("Custos inválidos")
        if min(self.fx, self.leverage, self.risk) <= 0 or self.risk > 1 or min(self.slip_pips, self.extra_pips) < 0:
            raise ValueError("Confira risco, custos e margem")


def spread(hour, extra):
    # Hypothetical server-hour schedule. DWX candles contain only bid prices.
    if hour in (23, 0):
        base = 3.0
    elif 7 <= hour < 20:
        base = 1.3
    else:
        base = 1.8
    return (base + extra) * PIP


def size(balance, price, risk, step, costs):
    """Size in base currency. Round down to a full increment, including margin."""
    if min(balance, price, risk, step) <= 0:
        return 0
    by_risk = balance * costs.risk / (risk * costs.fx)
    by_margin = balance * costs.leverage / (price * costs.fx)
    return math.floor(min(by_risk, by_margin) / step) * step


def rollover(start, end, sign, costs):
    days = (end.date() - start.date()).days
    weights = (1, 1, 3, 1, 1, 0, 0)
    points = costs.long_points if sign == 1 else costs.short_points
    return points * 0.00001 * sum(weights[(start.weekday() + i) % 7] for i in range(days))


def indicators(frame, minutes):
    data = _build_indicator_frame(aggregate(frame, minutes))
    if data is None or len(data) < 12:
        raise ValueError(f"Indicadores indisponíveis para {minutes} minutos")
    # Make a candle visible only at the end of its complete time interval.
    data.index = pd.DatetimeIndex(data.timestamp) + pd.Timedelta(minutes=minutes)
    return data


def aligned_trend(data, times, minutes):
    direction = data.dmi_buy.astype(int) - data.dmi_sell.astype(int)
    return direction.reindex(times, method="ffill",
                             tolerance=pd.Timedelta(minutes=minutes - 1)).fillna(0)


def signals(frames, minutes, *, chart=None, start=None):
    data = frames[minutes]
    trend = pd.Series(0, index=data.index)
    if minutes == 15:
        m30 = aligned_trend(frames[30], data.index, 30)
        h1 = aligned_trend(frames[60], data.index, 60)
        trend = h1.where(h1 == m30, 0)
    entries = {}
    exits = {"buy": set(), "sell": set()}
    possible = ((data.didi_buy_signal | data.didi_sell_signal)
                & (data.ADX_14 >= 23) & (data.ADX_14.diff() > 0)
                & (data.bb_width.diff() > 0)).to_numpy()
    for i in range(7, len(data)):
        stamp = data.index[i]
        window = data.iloc[max(0, i - 29):i + 1]
        if minutes != 60:
            for side in exits:
                if evaluate_exit(window, side, _prepared=True).should_exit:
                    exits[side].add(stamp)
        if not possible[i] or (minutes == 15 and not trend.iloc[i]):
            continue
        entry = evaluate_entry(window, chart_candles=0, _prepared=True)
        if entry is None:
            continue
        sign = 1 if entry.direction == "buy" else -1
        if minutes == 15 and sign != trend.iloc[i]:
            continue
        entries[stamp] = entry
    if chart is not None:
        from paper.decision_chart import decision_bars
        chart[str(minutes)] = decision_bars(data, entries, start, trend if minutes == 15 else None)
    return entries, exits


def protected_stop(stop, entry, sign, risk, close, profile):
    achieved = sign * (close - entry) / risk
    trigger = 1 if profile == "M30" else 0.5
    if achieved < trigger:
        return stop
    locked = 0.0
    if profile.startswith("MTF"):
        if achieved >= 1.5:
            locked = 1.0
        elif achieved >= 1:
            locked = 0.5
    return entry + sign * max(sign * (stop - entry), risk * locked)


def simulate_path(bars, start, signal, exits, profile, costs, trailing=None):
    """Return one candidate path in USD per base unit. Entry uses the next M5 open."""
    side = signal.direction
    sign = 1 if side == "buy" else -1
    first = bars[start]
    slip = costs.slip_pips * PIP
    entry = first.open + sign * slip
    if sign == 1:
        entry += spread(first.Index.hour, costs.extra_pips)
    stop = float(signal.stop_loss)
    target = float(signal.take_profit)
    risk = sign * (entry - stop)
    if risk <= 0 or sign * (target - entry) <= 0:
        return None
    reason = "fim"
    for i in range(start, len(bars)):
        bar = bars[i]
        ask_adjust = spread(bar.Index.hour, costs.extra_pips) if sign == -1 else 0
        opened = bar.open + ask_adjust
        # Working stops take precedence over a discretionary exit at the open.
        reverse = i > start and bar.Index in exits[side]
        high = opened if reverse else bar.high + ask_adjust
        low = opened if reverse else bar.low + ask_adjust
        touched = evaluate_paper_stop_target(side, stop, target, opened, high, low)
        if touched:
            reason, price = touched
            break
        if reverse:
            reason, price = "reversao", opened
            break
        price = bar.close + ask_adjust
        closed = bar.Index + pd.Timedelta(minutes=5)
        if closed.minute % PROFILES[profile] == 0:
            stop = protected_stop(stop, entry, sign, risk, price, profile)
            if trailing is not None and closed in trailing:
                stop = trail(stop, entry, sign, risk, price, trailing[closed]["atr"])
    swap = rollover(first.Index, bar.Index, sign, costs)
    return dict(entrada=first.Index, saida=bar.Index, lado=side, preco=entry,
                initial_stop=float(signal.stop_loss), final_stop=stop, target=target,
                risco_unitario=risk + slip, swap_unitario=swap, motivo=reason,
                resultado_unitario=sign * (price - entry) - slip + swap)


def candidates(frame, signals_for_period, profile, costs, trailing=None):
    entries, exits = signals_for_period
    bars = list(frame.itertuples())
    for stamp, signal in entries.items():
        if stamp not in frame.index:
            continue
        if profile == "MTF_horas" and not 7 <= stamp.hour < 20:
            continue
        trade = simulate_path(bars, frame.index.get_loc(stamp), signal, exits, profile, costs, trailing)
        if trade:
            yield trade


def account(paths, initial, step, costs, *, audit=None):
    """Use only closed P&L for new sizing. One position per independent account."""
    balance = peak = float(initial)
    drawdown = 0.0
    busy_until = None
    rejected = 0
    ledger = []
    for trade in paths:
        if busy_until is not None and trade["entrada"] <= busy_until:
            continue
        units = size(balance, trade["preco"], trade["risco_unitario"], step, costs)
        if units == 0:
            if audit is not None:
                risk = step * trade["risco_unitario"] * costs.fx
                margin = step * trade["preco"] * costs.fx / costs.leverage
                limit = balance * costs.risk
                reasons = []
                if risk > limit:
                    reasons.append("Risco acima do limite")
                if margin > balance:
                    reasons.append("Margem insuficiente")
                audit.append(dict(time=str(trade["entrada"])[:16], side=trade["lado"],
                                  risk=risk, margin=margin, limit=limit, balance=balance,
                                  reason=" e ".join(reasons) or "Volume abaixo do mínimo"))
            rejected += 1
            continue
        busy_until = trade["saida"]
        pnl = trade["resultado_unitario"] * units * costs.fx
        balance += pnl
        peak = max(peak, balance)
        drawdown = max(drawdown, 100 * (peak - balance) / peak)
        ledger.append({**trade, "unidades": units, "pnl_brl": pnl, "saldo": balance})
    best = max([0] + [t["pnl_brl"] for t in ledger])
    return dict(operacoes=len(ledger), recusadas=rejected, saldo=balance,
                sem_maior_ganho=balance-best, queda_realizada_pct=drawdown), ledger


def compare(frame, symbol, costs, start, *, next_open=None, chart=None, schedule=None, pool=None):
    frames = {m: indicators(frame, m) for m in (15, 30, 60)}
    if chart is not None:
        from paper.decision_chart import execution_bars
        chart["5"] = execution_bars(frame)
    if next_open is not None:
        stamp, price = next_open
        if stamp <= frame.index[-1]:
            raise ValueError("Abertura anterior à última vela fechada")
        frame = frame.copy()
        frame.loc[stamp] = dict(open=price, high=price, low=price, close=price, volume=0)
    summary, trades = [], []
    for minutes in (60, 30, 15):
        entries, exits = signals(frames, minutes, chart=chart, start=start)
        eligible = {stamp: signal for stamp, signal in entries.items() if stamp >= start}
        info = context(frames[minutes])
        if minutes == 30:
            for stamp, row in info.items():
                row["news"] = schedule.status(stamp) if schedule else "missing"
        if chart is not None:
            for bar in chart[str(minutes)]:
                bar.update(info[pd.Timestamp(bar["end"])])
        experiments = {}
        for profile, interval in PROFILES.items():
            if minutes == interval:
                experiments[profile] = list(candidates(frame, (eligible, exits), profile, costs))
        if minutes == 30:
            dynamic = list(candidates(frame, (eligible, exits), "M30", costs, info))
            for profile in VARIANTS + (CALENDAR if schedule is not None else ()):
                source_paths = dynamic if profile in ("M30_ATR", "M30_Completa") else experiments["M30"]
                experiments[profile] = [p for p in source_paths if allowed(profile, info[p["entrada"]], p["lado"])]
        for profile, paths in experiments.items():
            if pool is not None:
                from paper.portfolio import convert
                pool[profile] = convert(symbol, paths)
            for initial in (100, 200, 500, 1000):
                for step in (1000, 100, 10):
                    key = dict(simbolo=symbol, perfil=profile, inicial=initial, passo=step,
                               adicional_pips=costs.extra_pips)
                    audit = [] if chart is not None else None
                    result, ledger = account(paths, initial, step, costs, audit=audit)
                    if audit is not None:
                        result["refusals"] = audit
                    summary.append({**key, **result})
                    trades.extend({**key, **trade} for trade in ledger)
    return pd.DataFrame(summary), pd.DataFrame(trades)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("files", type=Path, nargs="+")
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--start", type=pd.Timestamp, default="2025-12-01")
    parser.add_argument("--end", type=pd.Timestamp, default="2026-12-01")
    parser.add_argument("--fx", type=float, default=5)
    parser.add_argument("--extra", type=float, default=0)
    parser.add_argument("--calendar", type=Path, help="Registro prospectivo de eventos MT5")
    parser.add_argument("--swaps", type=Path, help="JSON por símbolo com [pontos compra, pontos venda]")
    args = parser.parse_args()
    swaps = {"EURUSD.sd": [-8.207, 4.327]}
    if args.swaps:
        swaps.update(json.loads(args.swaps.read_bytes()))
    args.out.mkdir(exist_ok=True, parents=True)
    if pd.isna(args.start) or pd.isna(args.end) or args.start >= args.end:
        parser.error("Intervalo inválido")
    seen = set()
    summaries, ledgers = [], []
    for path in args.files:
        payload = json.loads(path.read_bytes())
        matches = [sym for sym in USD_PAIRS if f"{sym}_M5" in payload]
        if len(matches) != 1 or matches[0] in seen:
            parser.error(f"Use um único arquivo por par .sd em {path}")
        symbol = matches[0]
        seen.add(symbol)
        if symbol not in swaps:
            parser.error(f"Informe --swaps para {symbol}")
        costs = Costs(args.fx, long_points=swaps[symbol][0], short_points=swaps[symbol][1],
                      extra_pips=args.extra)
        frame = load_m5(path, symbol, completed_year=True)
        frame = frame[frame.index < args.end]
        sample = frame[frame.index >= args.start]
        if sample.empty or sample.index[0] - args.start > pd.Timedelta(days=5) or args.end - sample.index[-1] > pd.Timedelta(days=5):
            parser.error(f"Cobertura insuficiente para {symbol}")
        if sample.index.to_series().diff().max() > pd.Timedelta(days=5) or len(sample) < 150 * (args.end - args.start).days:
            parser.error(f"Lacuna extensa para {symbol}")
        schedule = Schedule(args.calendar, symbol) if args.calendar else None
        if schedule is not None and not any(schedule.status(t) != "missing" for t in sample.index):
            parser.error("Sem cobertura do calendário no período")
        summary, ledger = compare(frame, symbol, costs, args.start, schedule=schedule)
        summaries.append(summary)
        ledgers.append(ledger)
    summary = pd.concat(summaries, ignore_index=True)
    ledger = pd.concat(ledgers, ignore_index=True)
    args.out.joinpath("premissas.json").write_text(json.dumps({
        "inicio": str(args.start), "fim_exclusivo": str(args.end), "usd_brl": args.fx,
        "spread_adicional_pips": args.extra, "swaps": swaps,
        "risco": 0.01, "alavancagem": 500, "deslizamento_pips_por_lado": 0.1,
    }, indent=2))
    summary.to_csv(args.out / "resumo.csv", index=False, float_format="%.6f")
    ledger.to_csv(args.out / "operacoes.csv", index=False)
    if ledger.empty:
        for key in ("mes", "hora"):
            pd.DataFrame(columns=["simbolo", "perfil", "inicial", "passo", key, "size", "sum"]).to_csv(
                args.out / f"{key}.csv", index=False)
    else:
        by = ["simbolo", "perfil", "inicial", "passo"]
        ledger["mes"] = ledger.saida.dt.strftime("%Y-%m")
        ledger["hora"] = ledger.entrada.dt.hour
        for key in ("mes", "hora"):
            report = ledger.groupby(by + [key]).pnl_brl.agg(["size", "sum"])
            report.to_csv(args.out / f"{key}.csv", float_format="%.6f")
    print(summary.round(2).to_string(index=False))


if __name__ == "__main__":
    main()
