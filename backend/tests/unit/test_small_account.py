import unittest
from types import SimpleNamespace

import pandas as pd

from paper.small_account import (
    Costs, account, aligned_trend, protected_stop, rollover, simulate_path, size, spread,
)


class SmallAccountTests(unittest.TestCase):
    def test_risk_and_minimum(self):
        self.assertEqual(size(200, 1.1, 0.005, 1000, Costs()), 0)
        self.assertEqual(size(200, 1.1, 0.005, 100, Costs()), 0)
        self.assertEqual(size(200, 1.1, 0.005, 10, Costs()), 80)
        self.assertEqual(size(100, 1.1, 0.005, 10, Costs()), 40)
        self.assertEqual(size(100, 1.1, 0.005, 10, Costs(leverage=1)), 10)

    def test_alignment_has_no_future_or_stale_trend(self):
        stamp = pd.Timestamp("2026-11-10 12:00")
        data = pd.DataFrame({"dmi_buy": [True], "dmi_sell": [False]}, index=[stamp])
        times = pd.date_range("2026-11-10 11:45", periods=6, freq="15min")
        self.assertEqual(list(aligned_trend(data, times, 60)), [0, 1, 1, 1, 1, 0])

    def test_swap_weekend_and_wednesday(self):
        wed = pd.Timestamp("2026-11-11 18:00")
        mon = pd.Timestamp("2026-11-16 09:00")
        self.assertAlmostEqual(rollover(wed, mon, 1, Costs()), -8.207 * 5e-5)
        self.assertAlmostEqual(rollover(wed, mon, -1, Costs()), 4.327 * 5e-5)
        self.assertEqual(rollover(wed, wed, 1, Costs()), 0)

    def test_protection_never_loosens(self):
        for sign in (-1, 1):
            stop = 100 - sign * 10
            for close, protected in [(5, 0), (10, 5), (15, 10), (12, 10)]:
                stop = protected_stop(stop, 100, sign, 10, 100 + sign * close, "MTF")
                self.assertEqual(stop, 100 + sign * protected)

    def test_bid_ask_and_gap(self):
        bars = pd.DataFrame(dict(open=[1.1, 1.09], high=[1.101, 1.091],
                                 low=[1.099, 1.089], close=[1.1, 1.09]),
                            index=pd.date_range("2026-11-10 12:00", periods=2, freq="5min"))
        signal = SimpleNamespace(direction="buy", stop_loss=1.095, take_profit=1.12)
        trade = simulate_path(list(bars.itertuples()), 0, signal, {"buy": set()}, "H1", Costs())
        self.assertAlmostEqual(trade["resultado_unitario"], 1.09 - 1.1 - spread(12, 0) - 2e-5)
        self.assertEqual(trade["motivo"], "SL_HIT")
        signal = SimpleNamespace(direction="sell", stop_loss=1.1011, take_profit=1.05)
        trade = simulate_path(list(bars.itertuples()), 0, signal, {"sell": set()}, "H1", Costs())
        self.assertEqual(trade["saida"], bars.index[0])

    def test_balance_compounds_and_overlapping_signals_are_skipped(self):
        paths = [dict(entrada=i, saida=i+1, preco=1, risco_unitario=.005, resultado_unitario=-.005)
                 for i in range(3)]
        result, ledger = account(paths, 200, 10, Costs())
        self.assertEqual([t["unidades"] for t in ledger], [80, 70])
        self.assertAlmostEqual(result["saldo"], 196.25)
