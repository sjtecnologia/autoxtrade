import unittest
from decimal import Decimal
from unittest.mock import patch
from types import SimpleNamespace

import pandas as pd

from paper.backtest import replay
from paper.eurusd_lab import MinimumLot, aggregate


class LabTests(unittest.TestCase):
    def test_incomplete_bars_are_omitted(self):
        index = pd.date_range("2026-01-01", periods=6, freq="5min").delete(1)
        frame = pd.DataFrame(1, index=index, columns=["open","high","low","close","volume"])
        bars = aggregate(frame, 15)
        self.assertEqual(list(bars.volume), [3])
        self.assertEqual(bars.timestamp.iloc[0].minute, 15)

    def test_minimum_lot_risk_includes_realized_losses_and_margin(self):
        budget = MinimumLot(200, 1000, Decimal(5), 1, 500)
        price = Decimal("1.08")
        self.assertTrue(budget(price, Decimal("0.0004"), 0))
        self.assertFalse(budget(price, Decimal("0.0004"), Decimal("-0.001")))
        self.assertFalse(budget(price, Decimal("0.00053"), 0))
        budget.leverage = 20
        self.assertFalse(budget(price, Decimal("0.0001"), 0))

    def test_atr_entry_and_previous_range_filter(self):
        frame = pd.DataFrame(dict(timestamp=pd.date_range("2026-01-01", periods=12, freq="5min"),
                                  open=1.1, low=1.0999, high=1.1001, close=1.1, ATRr_14=0.001))
        frame.loc[8, "high"] = 1.104
        frame.loc[9, "low"] = 1.097
        signal = SimpleNamespace(direction="buy", entry_price=Decimal("1.1"),
                                 stop_loss=Decimal("1.09"), take_profit=Decimal("1.12"))
        with patch("paper.backtest._build_indicator_frame", return_value=frame), patch(
            "paper.backtest.evaluate_entry", side_effect=lambda window, **kw: signal if len(window)==9 else None
        ):
            self.assertEqual(replay(frame)["exit_reasons"], {"END_OF_DATA": 1})
            self.assertEqual(replay(frame, atr_stop_multiple=Decimal(2))["exit_reasons"], {"SL": 1})
            self.assertEqual(replay(frame, max_range_atr=2)["total_trades"], 0)
