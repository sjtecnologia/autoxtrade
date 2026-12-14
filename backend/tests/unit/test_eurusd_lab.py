import unittest
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from datetime import datetime, timezone
from paper.collect_eurusd import request
from paper.eurusd_lab import load_m5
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

    def test_symbol_routing(self):
        with TemporaryDirectory() as tmp:
            folder = Path(tmp)
            (folder / "DWX_Orders.txt").write_text('{"account_info":{"number":1234}}')
            source = folder / "DWX_Historic_Data.txt"
            start = datetime(2026, 1, 5, tzinfo=timezone.utc)
            end = datetime(2026, 1, 6, tzinfo=timezone.utc)
            times = pd.date_range(start, periods=90, freq="5min")
            rows = {t.strftime("%Y.%m.%d %H:%M"): dict(open=1, high=1, low=1, close=1, tick_volume=1)
                    for t in times}

            for symbol in ("EURUSD", "EURUSD.sd", "EURUSD.x"):
                def answer(_):
                    slot = folder / "DWX_Commands_0.txt"
                    self.assertIn(f"|GET_HISTORIC_DATA|{symbol},M5,", slot.read_text())
                    slot.unlink()
                    source.write_text(json.dumps({f"{symbol}_M5": rows}))

                source.unlink(missing_ok=True)
                with patch("paper.collect_eurusd.time.sleep", answer):
                    self.assertEqual(request(folder, "1234", start, end, symbol), rows)
                self.assertEqual(len(load_m5(source, symbol)), 89)
                if symbol != "EURUSD":
                    with self.assertRaises(ValueError):
                        load_m5(source)
