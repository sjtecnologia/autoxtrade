from unittest import TestCase
import numpy as np
import pandas as pd
from paper.bitcoin_v5 import candles, signals, align_signals, simulate, windows, choose
from trading.didi_strategy import _build_indicator_frame, evaluate_entry, evaluate_exit


class BitcoinTest(TestCase):
    def setUp(self):
        ix=pd.date_range("2024-01-01",periods=1200,freq="5min")
        p=100+np.random.default_rng(22).normal(0,.1,len(ix)).cumsum()
        self.f=pd.DataFrame(dict(open=p,high=p+.1,low=p-.1,close=p,volume=1.),index=ix)

    def test_aggregate_after_close(self):
        b=candles(self.f,15)
        self.assertEqual(b.timestamp.iloc[0],self.f.index[3])
        self.assertEqual(b.close.iloc[0],self.f.close.iloc[2])
        self.assertEqual(len(candles(self.f.iloc[1:],15)),len(b)-1)

    def test_original_didi(self):
        b=candles(self.f,5)
        ind=_build_indicator_frame(b)
        table=signals(b,ind,(3,8,20))
        self.assertGreater(table.side.abs().sum(),0)
        for i in np.unique(np.r_[np.arange(10,len(ind),23),np.flatnonzero(table.side)]):
            sample=ind.iloc[max(0,i-79):i+1]
            s=evaluate_entry(sample,_prepared=True,chart_candles=1)
            self.assertEqual(table.side.iloc[i],0 if s is None else 1 if s.direction=="buy" else -1)
            for side in ("buy","sell"):
                if i>=9:
                    self.assertEqual(table["close_"+side].iloc[i],evaluate_exit(sample,side,_prepared=True).should_exit)

    def test_no_peeking(self):
        def calc(f):
            b=candles(f,15)
            return align_signals(f,signals(b,_build_indicator_frame(b),(5,13,34)))
        changed=self.f.copy()
        changed.iloc[840:,:4]+=10
        np.testing.assert_array_equal(calc(self.f)[:841],calc(changed)[:841])

    def trade(self,bars,side=1,mode=0,rate=.01,opposite=False):
        sig=np.zeros((len(bars),4))
        sig[0]=side,0,0,5
        if opposite:
            sig[1,1]=1
        c=np.array([1.,1.,1.,100.,1.,10.,10.,100.,0.])
        px=np.array([[*bar,1.,1.,i*5.] for i,bar in enumerate(bars)])
        return simulate(px,sig,np.array([0]),len(bars),c,1100,rate,2.,2.,mode,False,0.,True)

    def test_ambiguous(self):
        for side in (-1,1):
            stats,log=self.trade([(100,145,60,100)],side)
            self.assertEqual(log[0,7],1)
            self.assertEqual(stats[0],1089)

    def test_insufficient_capital(self):
        stats,log=self.trade([(100,145,60,100)],rate=.005)
        self.assertEqual(stats[4],1)
        self.assertEqual(len(log),0)

    def test_progressive(self):
        stats,log=self.trade([(100,119,95,118),(118,119,100,102)],mode=2)
        self.assertEqual(log[0,1],1)
        self.assertEqual(stats[0],1104)

    def test_reversal_first(self):
        _,log=self.trade([(100,105,99,104),(104,130,80,99)],mode=1,opposite=True)
        self.assertEqual(log[0,7],3)
        self.assertEqual(log[0,5],1)

    def test_future(self):
        f=pd.DataFrame(index=[pd.Timestamp("2027-01-31 23:55")])
        self.assertEqual(len(list(windows(f,pd.Timestamp("2027-01-31")))),3)
        self.assertEqual(list(windows(f,pd.Timestamp("2027-02-05")))[-1][1],pd.Timestamp("2027-01-01"))

    def test_training_abstains(self):
        data=pd.DataFrame(dict(tempo="M15",medias="3/8/20",atr=2,alvo=2,saida="Fixa",
            banca=200,risco_pct=1,retorno=[3,-1],operacoes=51,queda=6,pernoites=0,
            spread=[1,1.5],cobertura=True))
        self.assertTrue(choose(data).empty)
        data.loc[1,"retorno"]=2
        self.assertEqual(choose(data).iloc[0].pior,2)


class CoverageTests(TestCase):
    def setUp(self):
        self.lo=pd.Timestamp("2025-02-01")
        self.hi=pd.Timestamp("2025-03-01")
        self.periods=[("Teste",self.lo,self.hi)]
        t=pd.date_range(self.lo,self.hi,freq="5min",inclusive="left")
        self.f=pd.DataFrame(dict(open=2.,high=3.,low=1.,close=2.,volume=4.),index=t[t.weekday<5])
        self.ref=self.f.resample("15min").agg(dict(open="first",high="max",low="min",close="last",volume="sum")).dropna()

    def test_verify_thin_month(self):
        from paper.bitcoin_v5 import monthly_audit
        self.assertEqual(len(self.f),5760)
        self.assertTrue(monthly_audit(self.f,self.ref,self.periods)[0].aceito.all())
        self.assertFalse(monthly_audit(self.f,None,self.periods)[0].aceito.all())
        self.assertFalse(monthly_audit(self.f.iloc[1:],self.ref,self.periods)[0].aceito.all())

    def test_empty_month(self):
        from paper.bitcoin_v5 import monthly_audit
        rows,gaps=monthly_audit(self.f.iloc[:0],self.ref,self.periods)
        self.assertFalse(rows.aceito.any())
        self.assertEqual(len(gaps),1)

    def test_long_gap(self):
        from paper.bitcoin_v5 import monthly_audit
        f=self.f.loc[self.lo+pd.Timedelta(days=10):]
        rows,gaps=monthly_audit(f,self.ref,self.periods)
        self.assertEqual(gaps.de.iloc[0],self.lo)
        self.assertFalse(rows.aceito.any())
