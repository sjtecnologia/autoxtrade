from unittest import TestCase
from unittest.mock import patch
import numpy as np
import pandas as pd
from paper import multi as lab


class MultiTest(TestCase):
    def frame(self,start,n):
        index=pd.date_range(start,periods=n,freq="30min")
        return pd.DataFrame(dict(open=1.,high=1.1,low=.9,close=1.,bb_lower=.9,
                                 bb_upper=1.1,ADX_14=25.,ATRr_14=.01),index=index)

    def test_sessions_first_break_only_and_dst(self):
        for start,hour in [("2025-03-07",16),("2025-03-14",15),("2025-04-04",16)]:
            f=self.frame(start,48)
            f.loc[f.index.hour>=hour,"close"]=1.2
            with patch.object(lab,"setups",return_value=[]):
                s=lab.strategies(f,"Europe/Athens")["Nova York"]
            self.assertEqual(s.abs().sum(),1)
            self.assertEqual(s.idxmax().hour,hour)

    def test_missing_range_is_not_carried_over(self):
        f=self.frame("2025-01-02 08:00",55)
        f=f.drop(pd.Timestamp("2025-01-03 08:30"))
        f.loc[f.index.day==3,"close"]=1.2
        self.assertFalse(lab.opening(f,f.index,8).any())

    def test_event_features_cannot_use_next_bar(self):
        f=self.frame("2025-02-10",144)
        f["close"]=1+np.sin(np.arange(len(f))*.25)*.3
        with patch.object(lab,"setups",return_value=[]):
            s=lab.strategies(f,"Europe/Athens")
            f.iloc[95:]=15.
            other=lab.strategies(f,"Europe/Athens")
        pd.testing.assert_frame_equal(s.iloc[:95],other.iloc[:95])

    def test_abnormal_atr_and_friday(self):
        f=self.frame("2025-02-05",144)
        f.loc[f.index[60],"ATRr_14"]=.03
        with patch.object(lab,"strategies",return_value=pd.DataFrame(1,index=f.index,columns=lab.NAMES)):
            ts={p[0] for p in lab.proposals(f,"UTC")}
        self.assertNotIn(f.index[60],ts)
        self.assertIn(f.index[59],ts)
        self.assertFalse(any(t.weekday()==4 and t.hour>=20 for t in ts))

    def test_no_future_training_and_no_signal_when_costs_fail(self):
        def trade(name,pnl):
            return dict(regime="Lateral",hora=6,estrategia=name,resultado=pnl)
        history=[(y,e,trade("EMA",1.)) for y in lab.YEARS[:2] for e in lab.SPREADS for _ in range(5)]
        history += [(lab.YEARS[2],0.,trade("EMA",-9999.))]
        selection,_,allowed=lab.learn(history,lab.YEARS[2])
        self.assertEqual(selection,{("Lateral",6):"EMA"})
        self.assertIn(("Lateral",6),allowed["EMA"])
        history.append((lab.YEARS[1],.5,trade("EMA",-10.)))
        self.assertFalse(lab.learn(history,lab.YEARS[2])[0])

    def test_cutoffs_and_missing_progress(self):
        s=dict(operacoes=200,queda_m5=10.,fator=1.31,retorno=3.)
        self.assertEqual(lab.verdict(s,[s]*5,[s]*3),[])
        self.assertTrue(lab.verdict(dict(s,fator=1.3),[s]*5,[s]*3))
        self.assertTrue(lab.verdict(s,[s]*5,[s]*2))
        self.assertTrue(lab.verdict(s,[s]*5,[s,s,dict(s,operacoes=0)]))
        self.assertTrue(lab.verdict(s,[s]*5,[s,s,dict(s,retorno=-10.)]))

    def test_account_risk_ledger(self):
        items=[]
        for i,profit in enumerate([.01,-.005]):
            t=pd.Timestamp("2025-02-05")+pd.Timedelta(days=i)
            items.append(("A",(t,t,1.,.005,np.array([profit]),"fim",1,("EMA",("Lateral",6)))))
        contracts={"A":dict(minimo=1000,passo=1000,maximo=5000000,alavancagem=500)}
        self.assertEqual(lab.evaluate(items,contracts,(200,.005,0),1)[0]["operacoes"],0)
        s,log=lab.evaluate(items,contracts,(200,.005,100),1)
        self.assertEqual(s["fator"],2)
        self.assertEqual(sum(r["resultado"] for r in log),s["saldo"]-200)
