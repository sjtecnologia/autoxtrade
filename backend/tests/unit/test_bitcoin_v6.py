import numpy as np
import pandas as pd
from unittest import TestCase
from paper import bitcoin_v6 as v


class ContinuousTests(TestCase):
    def setUp(self):
        self.px=np.array([[100,108,80,95,1,365,1300],[100,103,80,92,1,1,60],
                          [100,150,95,130,1,1,65]],dtype=float)
        self.sig=np.array([[1.,0,0,5]]*3)
        self.entries=np.arange(3)
        self.ctx=np.array([[1.,1.,0.]]*3)
        self.c=np.array([1.,.01,.01,100,1,10,10,100,0])

    def play(self,flags,adverse=False):
        return v.simulate(self.px,self.sig,self.entries,self.ctx,self.c,200,flags,False,0.,adverse)

    def test_control_v5(self):
        for stress in [True,False]:
            a,b=v.v5.simulate(self.px,self.sig,self.entries,3,self.c,200,.01,1.5,3.,2,stress,0.,True)
            d,e=v.simulate(self.px,self.sig,self.entries,self.ctx,self.c,200,0,stress,0.)
            np.testing.assert_allclose(a,d[:8])
            np.testing.assert_allclose(b,e[:,:9])

    def test_streak_crosses_year(self):
        _,log=self.play(v.STREAK)
        self.assertEqual(len(log),3)
        self.assertAlmostEqual(log[1,9],log[0,6]*.01)
        self.assertAlmostEqual(log[2,9],log[1,6]*.005)
        self.assertTrue((log[:,4]<=log[:,9]).all())

    def test_adverse(self):
        self.assertLess(self.play(0,True)[1][0,5],self.play(0)[1][0,5])

    def test_profit_floor(self):
        self.assertAlmostEqual(v.budget(v.LOCK,111,100,120,0),1.)
        self.assertEqual(v.budget(v.LOCK,109,100,120,0),0.)
        self.assertEqual(v.budget(v.LOCK,100,100,100,0),1.)

    def test_filters(self):
        self.assertFalse(v.allowed(v.TREND,1,0,1.))
        self.assertFalse(v.allowed(v.SHORT,1,1,1.))
        self.assertFalse(v.allowed(v.VOL,-1,-1,1.61))
        self.assertTrue(v.allowed(v.VOL|v.TREND,-1,-1,1.2))

    def test_context_only_uses_closed_bars(self):
        x=np.arange(500,dtype=float)+1
        f=pd.DataFrame(dict(high=x+1,low=x-1,close=x,spread=1))
        a=v.context(f)
        f.iloc[400:]=0
        np.testing.assert_allclose(a[:401],v.context(f)[:401])
        self.assertEqual(a[400,0],1.)

    def test_audit(self):
        ix=pd.date_range("2022-01-01",periods=6,freq="5min")
        f=pd.DataFrame(dict(open=1,high=3,low=1,close=2,volume=2),index=ix)
        ref=f.iloc[::3].copy()
        ref.volume=6
        self.assertTrue(v.compare(f,ref).empty)
        ref.iloc[0,4]=8
        self.assertEqual(v.compare(f,ref).campos.iloc[0],"volume")
        self.assertEqual(v.compare(f,ref.iloc[1:]).campos.iloc[0],"ausente M15")
