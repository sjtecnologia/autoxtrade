from types import SimpleNamespace as NS
from unittest import TestCase
import pandas as pd

from paper.markets_v3 import Trade, replay, size, path, train, COSTS


class PortfolioTests(TestCase):
    def setUp(self):
        self.c = NS(asset="BTCUSD", minimum=1, step=1, maximum=10, factor=1,
                    tick=1, stops=0, buy=1, sell=1, reference=100)
        self.t = pd.Timestamp("2023-05-02 10:00")
        self.m = NS(c=self.c, time=[self.t,self.t+pd.Timedelta(minutes=30)],
                    o=[100,125], h=[125,129], l=[95,100], close=[124,120],
                    atr=[10,10], spread=[1,1])

    def trade(self, hour=0, gain=1):
        start = self.t+pd.Timedelta(hours=hour)
        return Trade("BTCUSD",start,start,1,1,10,[(gain/2,gain)],"tempo",True,self.c)

    def play(self, seq):
        return replay(seq,100,.01,1,set(),[],{})

    def test_minimum(self):
        self.assertEqual(size(self.trade(),99,.01,1),(0,False))
        self.assertEqual(size(self.trade(),100,.01,1),(1,False))
        self.assertEqual(size(self.trade(),200,.01,1),(2,True))
        self.assertEqual(size(self.trade(),300,.01,1),(3,False))

    def test_conflict(self):
        r=self.play([self.trade(),self.trade()])
        self.assertEqual((r["saldo"],r["conflitos"],r["parciais"]),(101,1,0))

    def test_daily_reset(self):
        r=self.play([self.trade(0,4),self.trade(1,-2),self.trade(2),self.trade(24)])
        self.assertEqual((r["pausas"],r["saldo"]),(1,103))

    def test_frozen_hours(self):
        self.assertFalse(train([self.trade(0,-1)]*29+[
            self.trade(24*1000,-1)])[("BTCUSD",10)][2])
        self.assertTrue(train([self.trade(0,-1)]*30)[("BTCUSD",10)][2])

    def test_trailing_after_close(self):
        t=path(self.m,0,1,2,COSTS[0],0,True)
        self.assertEqual(t.end,self.m.time[1])
        self.assertEqual(t.reason,"stop")
        self.assertEqual(t.marks[-1],(62.5,30))

    def test_collision(self):
        self.m.h[0]=150
        self.m.l[0]=70
        for side in (1,-1):
            if side<0:
                self.m.l[0]=40
            t=path(self.m,0,side,2,COSTS[0],0,True)
            self.assertFalse(t.partial)
            self.assertEqual(t.marks[-1][0],-t.risk)

    def test_slippage_and_fee(self):
        self.assertGreater(path(self.m,0,1,2,COSTS[1],1,False).risk,
                           path(self.m,0,1,2,COSTS[0],0,False).risk)
