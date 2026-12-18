import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

import pandas as pd
from paper import demo_monitor as monitor


class MonitorTest(unittest.TestCase):
    def test_closed_bars_remain_frozen(self):
        self.assertEqual(monitor.merge_bars({"1": 1, "2": 2}, {"1": 8, "2": 3, "3": 4}),
                         {"1": 1, "2": 3, "3": 4})
        with self.assertRaises(ValueError):
            monitor.merge_bars({"1": 1}, {"2": 2, "3": 3})

    def test_position_excluded_from_closed_results(self):
        key = dict(simbolo="EURUSD.sd", perfil="H1", inicial=200, passo=10)
        row = dict(**key, entrada="2026-11-01 01:00", saida="2026-11-01 02:00",
                   lado="buy", unidades=10, preco=1, pnl_brl=1.5)
        summary = pd.DataFrame([key])
        ledger = pd.DataFrame([{**row, "motivo": "TP_HIT"},
                               {**row, "motivo": "fim", "pnl_brl": -2}])
        result = monitor.accounts(summary, ledger, True)
        self.assertEqual(result[0]["realizado"], 201.5)
        self.assertEqual(result[0]["aberta"]["pnl"], -2)
        self.assertIn(b"201,50", monitor.daily_csv({"EURUSD.sd": {"accounts": result}}))

    def test_update_only_consumes_open_of_last_bar(self):
        stamps = pd.date_range("2026-11-02", periods=100, freq="5min")
        bars = {s.strftime("%Y.%m.%d %H:%M"):dict(open=1, high=1, low=1, close=1, tick_volume=1)
                for s in stamps}
        bars[max(bars)]["high"] = 9
        with TemporaryDirectory() as folder, patch.object(monitor, "request", return_value=bars), \
                patch.object(monitor, "compare", return_value=(pd.DataFrame([dict(inicial=100)]), pd.DataFrame())) as run:
            root = Path(folder)
            (root / "DWX_Orders.txt").write_text(json.dumps({"account_info":{"number":1}}))
            args = (root, "EURUSD.sd", "1", root, (0,0))
            first = monitor.update(*args, {})
            monitor.update(*args, first)
            run.assert_called_once()
            self.assertEqual(run.call_args.args[0].high.max(), 1)
            self.assertEqual(run.call_args.kwargs["next_open"], (stamps[-1], 1))
            self.assertGreater(run.call_args.args[3], stamps[-1])
            (root / "DWX_Orders.txt").write_text(json.dumps({"account_info":{"number":2}}))
            with self.assertRaises(RuntimeError):
                monitor.update(*args, first)
