"""Replay offline do setup DiDi sobre candles históricos DWX, sem I/O externo."""
from __future__ import annotations

import argparse
import json
from collections.abc import Sequence
from datetime import datetime, timezone
from decimal import Decimal, ROUND_DOWN
from pathlib import Path

import pandas as pd

from trading.didi_strategy import (
    _build_indicator_frame, _compute_stop_loss, evaluate_entry, evaluate_exit,
    evaluate_paper_stop_target, evaluate_safe_break,
)

DEFAULT_DATA = Path("/Volumes/MT5Files/DWX/DWX_Historic_Data.txt")
SPREAD_RATE = Decimal("0.001")
COMMISSION_RATE = Decimal("0.001")
RR_TARGET = Decimal("2")
SIGNAL_EXIT_COST_SPREAD = Decimal("0.0001")  # 1 pip EURUSD por lado, hipótese ilustrativa


def load_candles(path: Path, symbol: str, timeframe: str = "M5") -> pd.DataFrame:
    from config import settings
    from trading.connectors.dwx import parse_server_timestamp

    payload = json.loads(path.read_text(encoding="utf-8"))
    rows = payload[f"{symbol}_{timeframe}"]
    frame = pd.DataFrame([
        {
            "timestamp": datetime.fromtimestamp(
                parse_server_timestamp(ts, settings.mt5_server_timezone), tz=timezone.utc
            ),
            "open": float(row["open"]), "high": float(row["high"]),
            "low": float(row["low"]), "close": float(row["close"]),
            "volume": float(row.get("tick_volume", 0)),
        }
        for ts, row in rows.items()
    ])
    return frame.sort_values("timestamp").drop_duplicates("timestamp").reset_index(drop=True)


def replay(
    frame: pd.DataFrame, *, adx_min: float = 23.0,
    require_momentum: bool = False, rr_target: float = 2.0,
    safe_break_rr: float = 1.0,
    auto_close_on_exit: bool = False,
    spread_price: Decimal = SPREAD_RATE,
    commission_rate: Decimal = COMMISSION_RATE,
    slippage_price: Decimal = Decimal("0"),
    score_from=None,
    atr_stop_multiple: Decimal | None = None,
    max_range_atr: float | None = None,
    entry_budget=None,
    _prepared: bool = False,
) -> dict:
    """Usa só barras já fechadas para sinal e evita posições simultâneas."""
    if atr_stop_multiple is not None and atr_stop_multiple <= 0:
        raise ValueError("ATR stop must be positive")
    if max_range_atr is not None and max_range_atr <= 0:
        raise ValueError("Range limit must be positive")
    if not _prepared:
        frame = _build_indicator_frame(frame)
    if frame is None or len(frame) < 12:
        return _metrics([])
    trades: list[dict] = []
    open_trade: dict | None = None
    settled = Decimal("0")
    last_entry_bar = -1
    # Skip flat bars without a DiDi trigger in the offline scenario comparison.
    triggers = None
    if _prepared:
        triggers = ((frame["didi_buy_signal"] | frame["didi_sell_signal"])
                    & (frame["ADX_14"] >= adx_min)
                    & (frame["ADX_14"].diff() > 0)
                    & (frame["bb_width"].diff() > 0)).to_numpy()
    for i in range(1, len(frame)):
        if open_trade is None and triggers is not None and not triggers[i]:
            continue
        window = frame.iloc[: i + 1]
        bar = frame.iloc[i]
        if open_trade:
            side = open_trade["side"]
            stop_target = evaluate_paper_stop_target(
                side, Decimal(str(open_trade["sl"])), Decimal(str(open_trade["tp"])),
                Decimal(str(bar.open)), Decimal(str(bar.high)), Decimal(str(bar.low)),
            )
            if stop_target is not None:
                reason, raw_exit = stop_target
                open_trade["exit"] = float(raw_exit)
                open_trade["exit_time"] = str(bar.timestamp)
                open_trade["reason"] = "SL" if reason == "SL_HIT" else "TP"
                trades.append(_settle(open_trade, spread_price, commission_rate, slippage_price))
                settled += Decimal(str(trades[-1]["pnl_net"]))
                open_trade = None
            else:
                # Runtime arms safe break from the latest completed candle.
                # Apply it after this candle's existing SL/TP checks, so it only
                # protects trades from the next bar onward.
                safe = evaluate_safe_break(
                    side=side,
                    entry_price=Decimal(str(open_trade["entry"])),
                    stop_loss=Decimal(str(open_trade["sl"])),
                    current_price=Decimal(str(bar.close)),
                    trigger_rr=Decimal(str(safe_break_rr)),
                )
                if safe.should_move:
                    open_trade["sl"] = float(safe.new_stop_loss)
                    open_trade["safe_break_armed"] = True
                if auto_close_on_exit and evaluate_exit(window, side, _prepared=True).should_exit:
                    open_trade["exit"] = float(bar.close)
                    open_trade["exit_time"] = str(bar.timestamp)
                    open_trade["reason"] = "STRATEGY"
                    trades.append(_settle(open_trade, spread_price, commission_rate, slippage_price))
                    settled += Decimal(str(trades[-1]["pnl_net"]))
                    open_trade = None
        if not open_trade and i - last_entry_bar >= 1 and (
            score_from is None or pd.Timestamp(bar.timestamp) >= pd.Timestamp(score_from)
        ):
            if max_range_atr is not None and bar.high - bar.low > max_range_atr * frame.iloc[i-1]["ATRr_14"]:
                continue
            evaluation = evaluate_entry(
                window, adx_min=adx_min, chart_candles=0,
                require_momentum_confirmation=require_momentum,
                rr_target=Decimal(str(rr_target)),
                safe_rr=Decimal(str(safe_break_rr)),
                _prepared=True,
            )
            if evaluation is not None:
                if i + 1 >= len(frame):
                    continue
                next_bar = frame.iloc[i + 1]
                stop, target = evaluation.stop_loss, evaluation.take_profit
                sign = 1 if evaluation.direction == "buy" else -1
                if atr_stop_multiple is not None:
                    distance = atr_stop_multiple * Decimal(str(bar["ATRr_14"]))
                    stop = evaluation.entry_price - sign * distance
                    target = evaluation.entry_price + sign * distance * Decimal(str(rr_target))
                if entry_budget is not None:
                    price = Decimal(str(next_bar.open))
                    risk = sign * (price - stop)
                    if risk <= 0 or sign * (target - price) <= 0:
                        continue
                    costs = 2 * (spread_price + slippage_price) + (price + stop) * commission_rate
                    if not entry_budget(price, risk + costs, settled):
                        continue
                open_trade = {
                    "side": evaluation.direction,
                    "signal_time": str(bar.timestamp),
                    "fill_time": str(next_bar.timestamp),
                    "entry": float(next_bar.open),
                    "sl": float(stop),
                    # Runtime keeps the stop and target derived from the signal
                    # candle; a gap at the next open changes the realized R:R.
                    "tp": float(target),
                    "safe_break_armed": False,
                }
                last_entry_bar = i
    if open_trade:
        final = frame.iloc[-1]
        open_trade["exit"] = float(final.close)
        open_trade["exit_time"] = str(final.timestamp)
        open_trade["reason"] = "END_OF_DATA"
        trades.append(_settle(open_trade, spread_price, commission_rate, slippage_price))
    return _metrics(trades)


def replay_signals(
    frame: pd.DataFrame,
    signals: Sequence[str],
    *,
    forward_candles: int,
    spread_price: Decimal,
    commission_rate: Decimal,
    slippage_price: Decimal,
    initial_capital: Decimal,
    max_open_positions: int = 1,
    risk_per_trade_pct: Decimal = Decimal("1"),
    max_position_pct: Decimal = Decimal("10"),
    contract_size: Decimal = Decimal("1"),
    volume_step: Decimal = Decimal("0.00000001"),
    min_quantity: Decimal | None = None,
    max_quantity: Decimal | None = None,
    leverage: Decimal = Decimal("1"),
    margin_rate: Decimal | None = None,
    rr_target: Decimal = Decimal("2"),
    safe_break_rr: Decimal = Decimal("1"),
    auto_close_on_exit: bool = False,
) -> dict:
    """Replay signals with DiDi-derived levels and paper portfolio limits.

    ML has no operational entry path: the signal candle supplies DiDi's
    technical stop, repriced at the next open while preserving distances.
    The label horizon is not a position exit. Open positions remain open at
    the test boundary and are marked to market, not counted as closed trades.
    """
    required = {"open", "high", "low", "close"}
    if not required.issubset(frame.columns):
        raise ValueError(f"Signal replay requires OHLC columns: {sorted(required)}")
    if len(frame) != len(signals):
        raise ValueError("Signals and OHLC rows must have the same length")
    if forward_candles < 1 or max_open_positions < 1:
        raise ValueError("Forward horizon and position limit must be positive")
    if initial_capital <= 0 or contract_size <= 0 or volume_step <= 0 or leverage <= 0:
        raise ValueError("Capital, contract size, volume step and leverage must be positive")
    if not Decimal("0") < risk_per_trade_pct <= Decimal("100"):
        raise ValueError("Risk per trade must be between 0 and 100 percent")
    if not Decimal("0") < max_position_pct <= Decimal("100"):
        raise ValueError("Maximum position size must be between 0 and 100 percent")
    if any(value < 0 for value in (spread_price, commission_rate, slippage_price)):
        raise ValueError("Execution costs cannot be negative")
    if margin_rate is not None and margin_rate <= 0:
        raise ValueError("Margin rate must be positive")
    if rr_target <= 0 or safe_break_rr <= 0:
        raise ValueError("Target and safe-break ratios must be positive")
    if auto_close_on_exit and ("volume" not in frame or len(frame) < 80):
        raise ValueError("Strategy exits require at least 80 OHLCV candles")

    frame = frame.reset_index(drop=True)
    if "atr" in frame:
        atr = frame["atr"]
    else:
        tr = pd.concat(
            [
                frame["high"] - frame["low"],
                (frame["high"] - frame["close"].shift(1)).abs(),
                (frame["low"] - frame["close"].shift(1)).abs(),
            ],
            axis=1,
        ).max(axis=1)
        atr = tr.rolling(14, min_periods=1).mean()
    equity = initial_capital
    peak = equity
    max_drawdown = Decimal("0")
    positions: list[dict] = []
    trades: list[dict] = []
    equity_curve: list[Decimal] = []
    max_concurrent_positions_seen = 0

    for i, row in frame.iterrows():
        remaining: list[dict] = []
        for position in positions:
            side = position["side"]
            stop_target = evaluate_paper_stop_target(
                side, Decimal(str(position["sl"])), Decimal(str(position["tp"])),
                Decimal(str(row["open"])), Decimal(str(row["high"])),
                Decimal(str(row["low"])),
            )
            reason = None
            exit_price = None
            if stop_target is not None:
                reason, exit_price = stop_target
            else:
                safe = evaluate_safe_break(
                    side=side,
                    entry_price=Decimal(str(position["effective_entry"])),
                    stop_loss=Decimal(str(position["sl"])),
                    current_price=Decimal(str(row["close"])),
                    trigger_rr=safe_break_rr,
                )
                if safe.should_move:
                    position["sl"] = float(safe.new_stop_loss)
                    position["safe_break_armed"] = True
                if auto_close_on_exit and evaluate_exit(frame.iloc[: i + 1], side).should_exit:
                    reason = "DIDI_EXIT"
                    exit_price = Decimal(str(row["close"]))
            if reason is not None:
                position["exit"] = float(exit_price)
                position["exit_time"] = str(row.get("timestamp", i))
                position["reason"] = reason
                settled = _settle(
                    position, spread_price, commission_rate, slippage_price
                )
                pnl = Decimal(str(settled["pnl_net"]))
                equity += pnl
                settled["pnl_net"] = float(pnl)
                settled["equity_at_entry"] = float(position["equity_at_entry"])
                settled["return_on_equity_pct"] = float(
                    pnl / position["equity_at_entry"] * 100
                )
                trades.append(settled)
            else:
                remaining.append(position)
        positions = remaining

        marked_equity = equity
        for position in positions:
            marked = {
                **position,
                "exit": float(row["close"]),
                "reason": "MARK_TO_MARKET",
            }
            marked_equity += Decimal(str(_settle(
                marked, spread_price, commission_rate, slippage_price
            )["pnl_net"]))
        peak = max(peak, marked_equity)
        if peak > 0:
            max_drawdown = max(max_drawdown, (peak - marked_equity) / peak)
        equity_curve.append(marked_equity)

        signal = signals[i]
        if signal not in ("LONG", "SHORT") or i + 1 >= len(frame):
            continue
        if len(positions) >= max_open_positions:
            continue

        entry_idx = i + 1
        entry_price = Decimal(str(frame.iloc[entry_idx]["open"]))
        signal_price = Decimal(str(row["close"]))
        side = "buy" if signal == "LONG" else "sell"
        signal_stop = _compute_stop_loss(
            frame.iloc[: i + 1], side, signal_price, Decimal(str(atr.iloc[i]))
        )
        stop_distance = abs(signal_price - signal_stop)
        stop_loss = entry_price - stop_distance if side == "buy" else entry_price + stop_distance
        take_profit = entry_price + stop_distance * rr_target if side == "buy" else entry_price - stop_distance * rr_target
        if stop_loss <= 0 or take_profit <= 0:
            continue
        free_capital = equity - sum(
            (
                Decimal(str(p["position_value"]))
                * Decimal(str(p["margin_rate"]))
                + Decimal(str(p["cost_reserve"]))
                for p in positions
            ),
            Decimal("0"),
        )
        risk_budget = equity * risk_per_trade_pct / Decimal("100")
        risk_quantity = risk_budget / (stop_distance * contract_size)
        round_trip_cost_per_unit = (
            Decimal("2") * (spread_price + slippage_price)
            + Decimal("2") * entry_price * commission_rate
        )
        notional_per_unit = (
            entry_price + round_trip_cost_per_unit
        ) * contract_size
        used_margin_rate = margin_rate or Decimal("1") / leverage
        capital_quantity = min(
            equity * max_position_pct / Decimal("100") * leverage
            / notional_per_unit,
            free_capital / (
                (entry_price * used_margin_rate + round_trip_cost_per_unit)
                * contract_size
            ),
        )
        quantity = min(risk_quantity, capital_quantity)
        quantity = (
            (quantity / volume_step).to_integral_value(rounding=ROUND_DOWN)
            * volume_step
        )
        if max_quantity is not None:
            quantity = min(
                quantity,
                (max_quantity / volume_step).to_integral_value(rounding=ROUND_DOWN)
                * volume_step,
            )
        if min_quantity is not None and quantity < min_quantity:
            continue
        if quantity <= 0:
            continue


        positions.append({
            "side": side,
            "signal": str(signal),
            "signal_time": str(row.get("timestamp", i)),
            "fill_time": str(frame.iloc[entry_idx].get("timestamp", entry_idx)),
            "entry": float(entry_price),
            "effective_entry": float(entry_price + spread_price + slippage_price if side == "buy" else entry_price - spread_price - slippage_price),
            "sl": float(stop_loss),
            "tp": float(take_profit),
            "safe_break_armed": False,
            "quantity": float(quantity),
            "contract_size": float(contract_size),
            "position_value": float(quantity * entry_price * contract_size),
            "margin_rate": float(used_margin_rate),
            "cost_reserve": float(
                quantity * round_trip_cost_per_unit * contract_size
            ),
            "equity_at_entry": equity,
        })
        max_concurrent_positions_seen = max(
            max_concurrent_positions_seen, len(positions)
        )

    net_pnls = [Decimal(str(trade["pnl_net"])) for trade in trades]
    gains = sum((pnl for pnl in net_pnls if pnl > 0), Decimal("0"))
    losses = abs(sum((pnl for pnl in net_pnls if pnl < 0), Decimal("0")))
    metrics = {
        "wins": sum(pnl > 0 for pnl in net_pnls),
        "losses": sum(pnl <= 0 for pnl in net_pnls),
        "win_rate_pct": round(
            sum(pnl > 0 for pnl in net_pnls) / len(net_pnls) * 100, 2
        ) if net_pnls else 0,
        "profit_factor": round(float(gains / losses), 4) if losses else (
            "inf" if gains else 0
        ),
        "pnl_price_units": round(float(sum(net_pnls, Decimal("0"))), 6),
        "expectancy_return_pct": round(
            sum(trade["return_on_equity_pct"] for trade in trades) / len(trades), 6
        ) if trades else 0,
        "max_drawdown_pct": round(float(max_drawdown * 100), 4),
        "ending_equity": float(equity_curve[-1] if equity_curve else equity),
        "equity_curve": [float(value) for value in equity_curve],
    }
    return {
        "trades": trades,
        "total_trades": len(trades),
        "open_positions": len(positions),
        "max_concurrent_positions": max_concurrent_positions_seen,
        "net_metrics_under_project_paper_costs": metrics,
    }


def _settle(
    trade: dict, spread_price: Decimal, commission_rate: Decimal,
    slippage_price: Decimal = Decimal("0"),
) -> dict:
    side_mult = 1 if trade["side"] == "buy" else -1
    raw_entry, raw_exit = Decimal(str(trade["entry"])), Decimal(str(trade["exit"]))
    quantity = Decimal(str(trade.get("quantity", 1)))
    contract_multiplier = quantity * Decimal(str(trade.get("contract_size", 1)))
    execution_cost = spread_price + slippage_price
    entry = raw_entry + execution_cost if side_mult == 1 else raw_entry - execution_cost
    exit_price = raw_exit - execution_cost if side_mult == 1 else raw_exit + execution_cost
    gross = (raw_exit - raw_entry) * side_mult * contract_multiplier
    spread_cost = spread_price * 2 * contract_multiplier
    slippage_cost = slippage_price * 2 * contract_multiplier
    commission = (entry + exit_price) * commission_rate * contract_multiplier
    net = gross - spread_cost - slippage_cost - commission
    return {**trade, "fill_entry": float(entry), "fill_exit": float(exit_price),
            "pnl_gross": float(gross), "spread_cost": float(spread_cost),
            "slippage_cost": float(slippage_cost),
            "pnl_after_spread": float(gross - spread_cost), "commission": float(commission),
            "pnl_net": float(net), "return_pct": float(net / (entry * contract_multiplier) * 100)}


def _metrics(trades: list[dict]) -> dict:
    def summarize(pnls: list[float], returns: list[float]) -> dict:
        gains = sum(x for x in pnls if x > 0)
        losses = abs(sum(x for x in pnls if x < 0))
        equity, peak, max_dd = 1.0, 1.0, 0.0
        for pct in returns:
            equity *= 1 + pct / 100
            peak = max(peak, equity)
            if peak:
                max_dd = max(max_dd, (peak - equity) / peak * 100)
        return {
            "wins": sum(x > 0 for x in pnls), "losses": sum(x <= 0 for x in pnls),
            "win_rate_pct": round(sum(x > 0 for x in pnls) / len(pnls) * 100, 2) if pnls else 0,
            "profit_factor": round(gains / losses, 4) if losses else ("inf" if gains else 0),
            "pnl_price_units": round(sum(pnls), 6),
            "expectancy_price_units": round(sum(pnls) / len(pnls), 6) if pnls else 0,
            "expectancy_return_pct": round(sum(returns) / len(returns), 6) if returns else 0,
            "max_drawdown_pct": round(max_dd, 4),
        }
    net = summarize([t["pnl_net"] for t in trades], [t["return_pct"] for t in trades])
    after_spread = summarize(
        [t["pnl_after_spread"] for t in trades],
        [t["pnl_after_spread"] / t["entry"] * 100 for t in trades],
    )
    gross = summarize([t["pnl_gross"] for t in trades], [t["pnl_gross"] / t["entry"] * 100 for t in trades])
    return {
        "bars": None, "trades": trades, "total_trades": len(trades),
        "gross_metrics": gross,
        "after_simulated_spread_metrics": after_spread,
        "net_metrics_under_project_paper_costs": net,
        "exit_reasons": {reason: sum(t["reason"] == reason for t in trades)
                         for reason in sorted({t["reason"] for t in trades})},
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--data", type=Path, default=DEFAULT_DATA)
    parser.add_argument("--symbol", default="EURUSD.pr")
    parser.add_argument("--timeframe", default="M5")
    parser.add_argument("--parquet", action="store_true", help="Lê backend/ml/data/FOREX/{symbol}/{timeframe}.parquet")
    parser.add_argument("--adx-min", type=float, default=23.0)
    parser.add_argument("--rr-target", type=float, default=2.0)
    parser.add_argument("--safe-break-rr", type=float, default=1.0)
    parser.add_argument("--auto-close-on-exit", action="store_true")
    parser.add_argument("--require-momentum", action="store_true")
    parser.add_argument("--spread-price", type=Decimal, default=SPREAD_RATE)
    parser.add_argument("--commission-rate", type=Decimal, default=COMMISSION_RATE)
    parser.add_argument("--slippage-price", type=Decimal, default=Decimal("0"))
    args = parser.parse_args()
    if args.parquet:
        frame = pd.read_parquet(
            Path(__file__).resolve().parents[1] / "ml" / "data" / "FOREX" / args.symbol / f"{args.timeframe}.parquet"
        )
        frame["timestamp"] = pd.to_datetime(frame["timestamp"], utc=True)
        source = "backend/ml/data parquet cache"
    else:
        frame = load_candles(args.data, args.symbol, args.timeframe)
        source = str(args.data)
    raw_bars = len(frame)
    result = replay(
        frame, adx_min=args.adx_min, rr_target=args.rr_target,
        safe_break_rr=args.safe_break_rr,
        auto_close_on_exit=args.auto_close_on_exit,
        require_momentum=args.require_momentum,
        spread_price=args.spread_price, commission_rate=args.commission_rate,
        slippage_price=args.slippage_price,
    )
    result.update({"symbol": args.symbol, "timeframe": args.timeframe, "bars": raw_bars,
                   "first_candle": str(frame.timestamp.iloc[0]), "last_candle": str(frame.timestamp.iloc[-1]),
                   "price_source": source, "spread_price_per_side": str(args.spread_price),
                   "commission_rate_per_side": str(args.commission_rate),
                   "slippage_price_per_side": str(args.slippage_price),
                   "illustrative_one_pip_cost_metrics": _metrics_with_cost(trades=result["trades"]),
                   "note": "Offline replay; signal on completed bar, entry next bar open, exit rule on completed bar, OHLC ambiguity resolves to stop first."})
    print(json.dumps(result, indent=2, ensure_ascii=False))


def _metrics_with_cost(trades: list[dict]) -> dict:
    """Recalcula custos ilustrativos para mostrar sensibilidade, sem alegar corretagem real."""
    adjusted = []
    for trade in trades:
        side = Decimal("1") if trade["side"] == "buy" else Decimal("-1")
        entry, exit_price = Decimal(str(trade["entry"])), Decimal(str(trade["exit"]))
        cost = SIGNAL_EXIT_COST_SPREAD * 2
        pnl = Decimal(str(trade["pnl_gross"])) - cost
        adjusted.append({"pnl": float(pnl), "pct": float(pnl / entry * 100)})
    return {
        "assumed_round_trip_cost_price_units": float(SIGNAL_EXIT_COST_SPREAD * 2),
        **_metrics([{ "pnl_net": x["pnl"], "pnl_after_spread": x["pnl"],
                      "return_pct": x["pct"], "pnl_gross": x["pnl"],
                      "entry": 1, "reason": "sensitivity"} for x in adjusted])["net_metrics_under_project_paper_costs"],
    }


if __name__ == "__main__":
    main()
