"""Closed bars for the paper monitor. Signals come directly from the replay."""
from datetime import timedelta

PRICE = ["open", "high", "low", "close"]
FIELDS = PRICE + ["ma3", "ma8", "ma20", "bb_upper", "bb_lower",
                  "ADX_14", "DMP_14", "DMN_14", "didi_short", "didi_long"]


def stamp(value):
    return value.strftime("%Y-%m-%d %H:%M")


def execution_bars(frame):
    return [dict(t=stamp(t), end=stamp(t + timedelta(minutes=5)), **prices)
            for t, prices in frame[PRICE].tail(180).to_dict("index").items()]


def decision_bars(data, entries, start, trend=None):
    visible = data.tail(max(180, int((data.index >= start).sum()))).copy()
    visible["strength"] = (data.ADX_14 >= 23) & (data.ADX_14.diff() > 0)
    visible["expanding"] = (data.bb_width > data.bb_width_ma * 1.05) & (data.bb_width.diff() > 0)
    columns = FIELDS + ["strength", "expanding", "didi_buy_signal", "didi_sell_signal"]
    rows = []
    for close, row in visible[columns].to_dict("index").items():
        signal = entries.get(close)
        row.update(t=stamp(data.at[close, "timestamp"]), end=stamp(close),
                   ready=close >= start, session=7 <= close.hour < 20,
                   trend=int(trend.at[close]) if trend is not None else None,
                   signal=signal.direction if signal else None)
        if signal:
            row.update(stop=float(signal.stop_loss), target=float(signal.take_profit))
        rows.append(row)
    return rows
