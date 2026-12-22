from types import SimpleNamespace
from unittest import TestCase

import numpy as np
import pandas as pd

from paper.diagnostic import Quotes, examine, prepare, sample, trade, width


class DiagnosticTest(TestCase):
    def setUp(self):
        self.t = pd.date_range("2026-01-07 23:50",periods=4,freq="5min")
        self.f = pd.DataFrame(dict(open=1.,high=1.,low=1.,close=1.),index=self.t)
        self.c = dict(spread_pips=1.3,compra=-2.,venda=1.)

    def test_no_cost_carry_and_sides(self):
        q = Quotes(self.f,self.c)
        for s in (1,-1):
            item = next(prepare(q,[(self.t[0],s,0,.0005,None)]))
            self.assertAlmostEqual(trade(q,item,"ATR",3,.5,4,friction=False)[4][-1],0.)
            carry = 3*(-2 if s==1 else 1)*.00001
            self.assertAlmostEqual(trade(q,item,"ATR",3,0,4)[4][-1],5*(carry-.00032))

    def test_collision_does_not_credit_high(self):
        self.f.loc[self.t[0],["high","low"]] = [1.01,.99]
        self.f.loc[self.t[1],"high"] = 1.005
        r = SimpleNamespace(entrada=self.t[0],saida=self.t[0],lado=1,unidades=100,
                            risco_rs=.505,extra=0,swap_rs=0,resultado=-.505,motivo="stop")
        a = examine(Quotes(self.f,self.c),r)
        self.assertTrue(a["ambigua"] and a["confere"] and a["voltou_1r_24h"])
        self.assertEqual(a["mfe_r"],0.)
        self.assertAlmostEqual(a["mae_r"],1.)
        r.resultado=1
        self.assertFalse(examine(Quotes(self.f,self.c),r)["confere"])

    def test_spread_hours(self):
        self.assertTrue(np.allclose(width(np.array([0,6,7,19,20,23]),1.4,.5)*10000,
                                    [3.5,2.3,1.9,1.9,2.3,3.5]))

    def test_matched_draws(self):
        t = self.t[0]
        pool = {(2026,23,50):[(t+pd.Timedelta(days=i),.001+i*.0001) for i in range(3)]}
        items = [(t,s,0,.01,None) for s in [-1,1]]
        a = sample(items,pool,np.random.default_rng(123))
        self.assertEqual(a,sample(items,pool,np.random.default_rng(123)))
        self.assertEqual(len(set(x[0] for x in a)),2)
        self.assertEqual([x[1] for x in a],[-1,1])
        for x in a:
            self.assertIn((x[0],x[3]),pool[2026,23,50])
