import json
import unittest
from types import SimpleNamespace

import pandas as pd

from paper.decision_chart import FIELDS, decision_bars, execution_bars


class ChartTest(unittest.TestCase):
    def test_closed_times_and_original_signal(self):
        times = pd.date_range("2026-11-02 06:45", periods=3, freq="15min")
        data = pd.DataFrame(1.0, columns=FIELDS, index=times)
        data["timestamp"] = times - pd.Timedelta(minutes=15)
        data["ADX_14"] = [22, 23, 24]
        data["didi_buy_signal"], data["didi_sell_signal"] = True, False
        data["bb_width"], data["bb_width_ma"] = [1., 1.05, 1.1], 1.
        entry = SimpleNamespace(direction="buy", stop_loss=.95, take_profit=1.1)
        rows = decision_bars(data, {times[2]:entry}, times[1], pd.Series([0, -1, 1], index=times))
        json.dumps(rows, allow_nan=False)
        self.assertFalse(rows[0]["ready"])
        self.assertFalse(rows[0]["session"])
        self.assertTrue(rows[1]["session"])
        self.assertTrue(rows[1]["strength"])
        self.assertFalse(rows[1]["expanding"])
        self.assertIsNone(rows[1]["signal"])
        self.assertTrue(rows[2]["expanding"])
        self.assertEqual(rows[2]["trend"], 1)
        self.assertEqual(rows[2]["signal"], "buy")
        self.assertEqual(rows[2]["t"], "2026-11-02 07:00")
        self.assertEqual(rows[2]["end"], "2026-11-02 07:15")

    def test_bounded_m5_history(self):
        data = pd.DataFrame(1., columns=FIELDS, index=pd.date_range("2026-11-02", periods=181, freq="5min"))
        rows = execution_bars(data)
        self.assertEqual(len(rows), 180)
        self.assertEqual(rows[0]["end"], "2026-11-02 00:10")
        self.assertNotIn("signal", rows[0])
