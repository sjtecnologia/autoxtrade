from types import SimpleNamespace
from unittest import TestCase
import numpy as np
import pandas as pd
from paper.markets import Market,simulate,indicators,coverage,summarize,PERIODS


class MarketTests(TestCase):
    def setUp(self):
        self.f=pd.DataFrame(dict(open=100.,low=99.95,high=100.05,close=100.,spread=2),
            index=pd.date_range("2025-01-06 10:00",periods=200,freq="30min"))
        self.c=SimpleNamespace(tick=.01,point=.01,minimum=.01,step=.01,maximum=10.,
               buy=50,sell=50,factor=10.,inverse=0,reference=100.,spread=.03,stops=0.)
        self.m=Market(self.f,self.c,"Europe/Athens")
        self.m.atr=np.full(len(self.f),.1)
        self.m.h,self.m.l,self.m.o=self.m.h.copy(),self.m.l.copy(),self.m.o.copy()

    def test_costs_and_short(self):
        for side in [1,-1]:
            p=self.m.path(1,side,1,5,2)
            self.assertAlmostEqual(p[5][-1],-.04*50-10)
            self.assertEqual(p[1],4)
            self.assertAlmostEqual(self.m.path(1,side,1.5,5,0)[5][-1],-.05*50)

    def test_gap_and_collision(self):
        self.m.h[2]=101.
        self.m.l[2]=99.
        p=self.m.path(1,1,1,6,0)
        self.assertTrue(p[-1])
        self.assertEqual(p[-2],"stop")
        self.assertAlmostEqual(-p[5][-1],p[3])
        self.m.o[2]=99.
        p=self.m.path(1,1,1,6,0)
        self.assertEqual(p[-2],"gap")
        self.assertLess(p[5][-1],-p[3])

    def test_inverse_conversion(self):
        self.c.inverse=1
        self.assertAlmostEqual(self.m.value(150),50/150)
        self.assertAlmostEqual(self.m.value(100),.5)

    def test_no_minimum_override_and_no_overlap(self):
        p=self.m.path(1,1,1,5,0)
        journal=[]
        r=simulate(self.m,[p,p],200,journal)
        self.assertEqual(r["operacoes"],1)
        self.assertLessEqual(journal[0]["risco"],1)
        self.c.minimum=1
        self.assertEqual(simulate(self.m,[p],200)["recusas"],1)

    def test_future_bar_does_not_affect_entry(self):
        old,atr=indicators(self.f,"Europe/Athens")
        self.f.iloc[153:,:]=500
        new,atr2=indicators(self.f,"Europe/Athens")
        pd.testing.assert_frame_equal(old.iloc[:154],new.iloc[:154])
        self.assertEqual(atr[153],atr2[153])
        self.assertFalse(coverage(self.f,PERIODS[0][1],PERIODS[0][2]))

    def test_gate(self):
        rows=pd.DataFrame([dict(ativo="EURUSD",simbolo="EURUSD.sd",regra="Regime",banca=200,
            periodo=period,spread=stress,retorno=15,queda=4,operacoes=60,selic=10,saldo=230,
            mediana=100,recusas=0,piso=20,cobertura=True,pernoites=0)
            for period,_,_ in PERIODS for stress in (1.,1.5)])
        self.assertTrue(summarize(rows).passou.iloc[0])
        for key,value in [("cobertura",False),("pernoites",1),("selic",np.nan),("retorno",10),("operacoes",49),("queda",11)]:
            d=rows.copy()
            d.loc[5,key]=value
            self.assertFalse(summarize(d).passou.iloc[0])
