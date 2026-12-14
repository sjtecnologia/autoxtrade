import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from paper.live_quotes import quotes, subscribe
from paper.small_account import account, Costs


class LiveQuoteTest(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.folder = Path(tmp.name)
        (self.folder / "DWX_Orders.txt").write_text('{"account_info":{"number":1}}')
        self.path = self.folder / "DWX_Market_Data.txt"
        self.path.write_text(json.dumps({"EURUSD": {}, "EURUSD.sd": {"bid": 1.1, "ask": 1.2},
                                        "GBPUSD.sd": {"bid": 1.3, "ask": 1.2}}))
        self.args = (self.folder, "1", ["EURUSD.sd", "GBPUSD.sd"])

    def test_quote_validity(self):
        self.assertEqual(list(quotes(*self.args)), ["EURUSD.sd"])
        self.assertFalse(quotes(self.folder, "2", self.args[2]))
        os.utime(self.path, (1, 1))
        self.assertFalse(quotes(*self.args))

    def test_subscription_preserves_symbols_and_pending(self):
        self.assertFalse(subscribe(self.folder, "2", self.args[2]))
        self.assertTrue(subscribe(*self.args))
        path = self.folder / "DWX_Commands_0.txt"
        original = path.read_text()
        self.assertTrue(original.endswith("|SUBSCRIBE_SYMBOLS|EURUSD,EURUSD.sd,GBPUSD.sd:>"))
        self.assertFalse(subscribe(*self.args))
        self.assertEqual(path.read_text(), original)

    def test_refusals_distinct_from_position_conflicts(self):
        trade = dict(entrada=1, saida=2, lado="buy", preco=1, risco_unitario=.01, resultado_unitario=0)
        log = []
        account([trade], 200, 1000, Costs(), audit=log)
        self.assertEqual(log[0]["reason"], "Risco acima do limite")
        account([{**trade, "risco_unitario": .00001}], 2, 1000, Costs(leverage=1, risk=1), audit=log)
        self.assertEqual(log[1]["reason"], "Margem insuficiente")
        account([trade, trade], 200, 10, Costs(), audit=log)
        self.assertEqual(len(log), 2)
