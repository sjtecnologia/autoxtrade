import plistlib
from pathlib import Path
import unittest
import pandas as pd

from paper.annual import Market, SPLIT
from paper.guardian import health
from paper.mac_service import config
from paper.portfolio import simulate, shared, Costs
from paper.small_account import compare


def path(symbol, start, finish, profit=.001, reason="TP"):
    return dict(symbol=symbol,entry=start,exit=finish,price=1,profit=profit,
                risk=.002,side="buy",reason=reason)


class PortfolioTests(unittest.TestCase):
    def test_tie_and_no_overlap(self):
        trades=[path("B",1,4),path("A",1,3),path("C",3,5),path("D",4,6)]
        row,ledger=simulate(trades,200,10,Costs())
        self.assertEqual([t["symbol"] for t in ledger],["A","D"])
        self.assertEqual(row["conflicts"],2)
        self.assertEqual(ledger[0]["risk_brl"],2)

    def test_no_reinvestment_of_open_profit(self):
        row,_=simulate([path("A",1,4,reason="fim")],100,10,Costs(),True)
        self.assertEqual(row["balance"],100)
        self.assertGreater(row["position"]["pnl"],0)
        self.assertEqual(row["count"],0)

    def test_minimum_volume_and_reinvestment(self):
        trades=[path("A",1,2,-.002),path("B",3,4)]
        self.assertEqual(simulate(trades,100,1000,Costs())[0]["rejected"],2)
        _,log=simulate(trades,100,10,Costs())
        self.assertEqual([t["units"] for t in log],[100,90])

    def test_wait_for_synchrony(self):
        r=dict(pool={"M30":[]},status="Atualizado",inicio="1",vela="2")
        self.assertNotIn("rows",shared(dict(A=r,B=dict(r,vela="3"))))
        self.assertNotIn("rows",shared(dict(A=r,B=dict(r,restart=True))))
        self.assertEqual(len(shared(dict(A=r,B=r))["rows"]),12)

    def test_no_validation_leak(self):
        index=pd.date_range(SPLIT-pd.Timedelta(minutes=10),periods=3,freq="5min")
        frame=pd.DataFrame(dict(open=[1]*3,high=[1,1,2],low=[1,1,.1],close=[1,1,1]),index=index)
        market=Market(frame,"A",Costs())
        self.assertEqual(market.path(index[0],1,.9,2)["reason"],"fim")
        self.assertEqual(market.path(index[2],1,.9,2)["reason"],"SL")

    def test_supervisor(self):
        cfg=plistlib.loads(plistlib.dumps(config("1",Path("/a b"),Path("/logs"))))
        self.assertTrue(cfg["KeepAlive"] and cfg["RunAtLoad"])
        self.assertEqual(cfg["WorkingDirectory"],"/a b")
        self.assertIn("paper.guardian",cfg["ProgramArguments"])
        self.assertIn("Agenda",health({"A":["Atualizado","missing","1"]}))
        self.assertIn("MT5",health({"A":["Pausa","missing","1"]}))

    def test_pool_is_independent_of_sizing(self):
        from unittest.mock import patch
        from types import SimpleNamespace
        times=pd.date_range("2026-01-01",periods=3,freq="5min")
        df=pd.DataFrame(dict(open=1.,high=1.01,low=.99,close=1.,volume=1.),index=times)
        pool={}
        with patch("paper.small_account.indicators",return_value=df), \
             patch("paper.small_account.context",return_value={times[0]:dict(regime=1,room_buy=True)}), \
             patch("paper.small_account.signals",return_value=({times[0]:SimpleNamespace(
                 direction="buy",stop_loss=.995,take_profit=1.02)},{"buy":set(),"sell":set()})):
            compare(df,"EURUSD.sd",Costs(),times[0],pool=pool)
        self.assertEqual(len(pool),8)
        self.assertEqual(pool["M30"][0]["symbol"],"EURUSD.sd")
