"""Compare fixed DiDi rules on archived DWX candles. No trading connection."""
import argparse
import json
from decimal import Decimal
from pathlib import Path

import pandas as pd

from paper.backtest import replay
from paper.collect_eurusd import SYMBOLS
from trading import didi_strategy

PROFILES = {
    "original": {},
    "reversao": {"auto_close_on_exit": True},
    "stop_2atr": {"atr_stop_multiple": Decimal("2")},
    "protecao_0.5R": {"safe_break_rr": 0.5},
    "filtro_2atr": {"max_range_atr": 2.0},
    "combinado": {
        "auto_close_on_exit": True, "atr_stop_multiple": Decimal("2"),
        "safe_break_rr": 0.5, "max_range_atr": 2.0,
    },
}


def load_m5(path, symbol="EURUSD", *, completed_year=False, closed_archive=False):
    payload = json.loads(path.read_bytes())
    key = f"{symbol}_M5"
    if key not in payload:
        raise ValueError(f"Histórico incompatível. Esperado {key}, encontrado {list(payload)}")
    rows = payload[key]
    frame = pd.DataFrame.from_dict(rows, orient="index").sort_index()
    frame.index = pd.to_datetime(frame.index, format="%Y.%m.%d %H:%M")
    frame = frame.rename(columns={"tick_volume": "volume"})
    frame = frame[["open", "high", "low", "close", "volume"]].astype(float)
    prices = frame[["open", "high", "low", "close"]]
    if (len(frame) < 81 or frame.index.has_duplicates or (frame.index.minute % 5).any()
            or frame.isna().any().any() or (frame.abs() == float("inf")).any().any()
            or (prices <= 0).any().any() or (frame.volume < 0).any()
            or (frame.low > prices.min(axis=1)).any() or (frame.high < prices.max(axis=1)).any()):
        raise ValueError("Verifique os dados de EURUSD M5")
    if closed_archive:
        if frame.index[-1] >= pd.Timestamp.now(tz="UTC").tz_localize(None).normalize().replace(day=1):
            raise ValueError("Arquivo inclui mês em andamento")
        return frame
    # The last DWX candle may still be forming.
    if completed_year and frame.index[-1] < pd.Timestamp("2026-12-01") and pd.Timestamp.now(tz="UTC") >= pd.Timestamp("2026-12-02", tz="UTC"):
        return frame
    return frame.iloc[:-1]


def aggregate(frame, minutes):
    groups = frame.resample(f"{minutes}min")
    bars = groups.agg({"open": "first", "high": "max", "low": "min",
                       "close": "last", "volume": "sum"})
    return bars[groups.size() == minutes // 5].rename_axis("timestamp").reset_index()


class MinimumLot:
    """One minimum lot, account in BRL, fixed illustrative USD/BRL."""
    def __init__(self, capital, units, fx, risk_pct, leverage):
        self.capital = capital
        self.scale = units * fx
        self.risk_pct = risk_pct
        self.leverage = leverage
        self.rejected = 0

    def __call__(self, price, risk, settled):
        balance = self.capital + settled * self.scale
        margin = price * self.scale / self.leverage
        if margin > balance or risk * self.scale > balance * self.risk_pct / 100:
            self.rejected += 1
            return False
        return True


def compare(frame, args, period, start=None):
    for minutes in (5, 15, 30, 60):
        bars = aggregate(frame, minutes)
        if len(bars) < 81:
            print(period, minutes, "min: histórico insuficiente")
            continue
        print(period, minutes, "min |", len(bars), "velas com aquecimento", flush=True)
        indicators = didi_strategy._build_indicator_frame(bars)
        if indicators is None or len(indicators) < 12:
            raise RuntimeError("Indicadores indisponíveis")
        for name, profile in PROFILES.items():
            for capital in (None, Decimal(100), Decimal(200)):
                budget = None
                if capital:
                    budget = MinimumLot(capital, args.units, args.fx, args.risk, args.leverage)
                result = replay(
                    indicators, _prepared=True, **profile, entry_budget=budget, score_from=start,
                    spread_price=args.spread / 20000, commission_rate=args.commission,
                    slippage_price=args.slippage / 10000,
                )
                trades = result["trades"]
                net = sum(Decimal(str(t["pnl_net"])) for t in trades)
                best = max([0] + [float(t["pnl_net"]) for t in trades])
                balance = float(capital + net * budget.scale) if budget else None
                yield {
                    "periodo": period, "min": minutes, "perfil": name,
                    "banca": int(capital) if capital else "livre",
                    "operacoes": len(trades), "pips": round(float(net * 10000), 2),
                    "pips_sem_maior_ganho": round((float(net) - best) * 10000, 2),
                    "recusadas": budget.rejected if budget else 0,
                    "saldo_brl": round(balance, 2) if budget else None,
                }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("arquivo", type=Path)
    parser.add_argument("--symbol", choices=SYMBOLS, default="EURUSD")
    parser.add_argument("--annual", action="store_true")
    parser.add_argument("--out", type=Path, required=True)
    for key, default in {"fx": "5", "units": "1000", "risk": "1", "leverage": "500",
                         "spread": "1.3", "commission": "0", "slippage": "0"}.items():
        parser.add_argument("--" + key, type=Decimal, default=Decimal(default))
    args = parser.parse_args()
    for key, value in vars(args).items():
        if isinstance(value, Decimal) and (not value.is_finite() or value < 0):
            parser.error(key)
    if min(args.fx, args.units, args.risk, args.leverage) <= 0 or args.risk > 100:
        parser.error("Confira câmbio, unidades, risco e alavancagem")
    if didi_strategy.ta is None:
        parser.error("Instale pandas-ta")
    frame = load_m5(args.arquivo, args.symbol, completed_year=args.annual)
    if args.annual:
        start, split, end = map(pd.Timestamp, ["2025-12-01", "2026-08-01", "2026-12-01"])
        frame = frame[(frame.index >= start) & (frame.index < end)]
        counts = frame.resample("MS").size()
        if len(counts) != 12 or counts.min() < 4500 or frame.index.to_series().diff().max() > pd.Timedelta(days=5):
            parser.error("Cobertura anual insuficiente. Confira o histórico do terminal.")
        print("Velas por mês", counts.to_dict())
        rows = list(compare(frame[frame.index < split], args, "dez-jul"))
        # Include earlier candles only for indicator warm-up. Each period starts flat.
        rows.extend(compare(frame, args, "ago-nov", split))
    else:
        rows = list(compare(frame, args, "amostra"))
    table = pd.DataFrame(rows)
    table.insert(0, "simbolo", args.symbol)
    table.to_csv(args.out, index=False, encoding="utf-8-sig")
    print(table.to_string(index=False))


if __name__ == "__main__":
    main()
