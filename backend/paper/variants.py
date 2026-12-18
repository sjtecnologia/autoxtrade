"""Experimental paper profiles. All timestamps are broker wall time."""
from bisect import bisect_left
from datetime import datetime, timedelta
import pandas as pd

VARIANTS = ("M30_SR", "M30_Tendencia", "M30_ATR", "M30_Completa")
CALENDAR = ("M30_Controle", "M30_Noticias")


class Schedule:
    """Only snapshots published strictly before the decision may be used."""
    def __init__(self, path, symbol):
        self.times, self.events = [], []
        if path is None or not path.exists():
            return
        pair = {symbol[:3], symbol[3:6]}
        for line in path.read_text(encoding="ascii", errors="replace").splitlines():
            try:
                stamp, *events = line.split("|")
                if not events or events.pop() != "OK":
                    continue
                recorded = datetime.strptime(stamp, "%Y.%m.%d %H:%M:%S")
                if pd.isna(recorded) or (self.times and recorded <= self.times[-1]):
                    continue
                relevant = []
                for event in events:
                    code, mode, when = event.split(",")
                    if code not in {"USD", "EUR", "GBP", "AUD", "NZD"} or mode not in ("T", "D"):
                        raise ValueError()
                    date = datetime.strptime(when, "%Y.%m.%d %H:%M")
                    if pd.isna(date):
                        raise ValueError()
                    if code in pair:
                        relevant.append((mode, date))
                self.times.append(recorded)
                self.events.append(relevant)
            except (ValueError, OverflowError):
                continue

    def status(self, stamp):
        i = bisect_left(self.times, stamp) - 1
        if i < 0 or stamp - self.times[i] > timedelta(minutes=20):
            return "missing"
        for mode, date in self.events[i]:
            if (mode == "D" and stamp.date() == date.date()) or abs(stamp-date) <= timedelta(minutes=30):
                return "blocked"
        return "clear"


def context(data):
    # Exclude the breakout candle from the preceding range.
    low = data.low.shift().rolling(20).min()
    high = data.high.shift().rolling(20).max()
    atr = data.ATRr_14
    result = {}
    for t, lo, hi, close, vol, slope, adx in zip(data.index, low, high, data.close, atr,
                                                data.ma20.diff(5), data.ADX_14):
        trend = 0
        if adx >= 25 and abs(slope) >= vol * .25:
            trend = 1 if slope > 0 else -1
        ready = pd.notna(lo) and pd.notna(hi)
        result[t] = dict(support=float(lo) if ready else None, resistance=float(hi) if ready else None,
                         regime=trend, atr=float(vol),
                         room_buy=bool(ready and (close > hi or hi-close >= vol)),
                         room_sell=bool(ready and (close < lo or close-lo >= vol)))
    return result


def allowed(profile, row, side):
    if profile in ("M30_Tendencia", "M30_Completa") and row["regime"] != (1 if side == "buy" else -1):
        return False
    if profile in ("M30_SR", "M30_Completa") and not row["room_" + side]:
        return False
    if profile == "M30_Controle":
        return row["news"] != "missing"
    if profile == "M30_Noticias":
        return row["news"] == "clear"
    return True


def trail(stop, entry, sign, risk, close, atr):
    if sign*(close-entry) < risk * .5 or atr <= 0:
        return stop
    return sign * max(sign*stop, sign*close - 2*atr)
