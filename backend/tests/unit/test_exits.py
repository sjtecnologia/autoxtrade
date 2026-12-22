from unittest import TestCase
import pandas as pd
from paper.exits import Study, Costs, BASE, RULES, summarize, forward


class ExitTest(TestCase):
    def market(self,start="2026-01-05 10:00",bars=72):
        idx=pd.date_range(start,periods=bars,freq="5min")
        frame=pd.DataFrame(dict(open=1.,low=.9999,high=1.0001,close=1.),index=idx)
        data=pd.DataFrame(dict(ATRr_14=.0004,didi_sell_signal=False,dmi_sell=False,
                               didi_buy_signal=False,dmi_buy=False),index=idx[::6])
        data.loc[idx[6],["didi_sell_signal","dmi_sell"]]=True
        m=Study(frame,"EURUSD.sd",Costs(),0,1.3,data)
        m.open,m.low,m.high=m.open.copy(),m.low.copy(),m.high.copy()
        return m

    def test_clock_and_reversal_at_open_before_intrabar_hit(self):
        m=self.market()
        m.low[48]=.99
        v=dict(m.variants(m.times[0],1,.999))
        self.assertCountEqual(v,RULES)
        self.assertEqual(v[BASE]["reason"],"SL")
        self.assertEqual(v["4h"]["reason"],"prazo")
        self.assertEqual(v["Reversão"]["exit"],m.times[6])
        self.assertAlmostEqual(v["4h"]["profit"],-.00015)

    def test_friday_cutoff_and_late_entries(self):
        m=self.market("2026-01-09 19:00")
        self.assertEqual(dict(m.variants(m.times[0],1,.999))["Sexta"]["exit"],m.times[12])
        self.assertNotIn("Sexta",dict(m.variants(m.times[12],1,.999)))

    def test_no_same_candle_protection_and_gap(self):
        m=self.market()
        m.high[1]=1.0018
        m.open[2]=m.low[2]=.9995
        v=dict(m.variants(m.times[0],1,.999))
        for name in ("ATR","Proteção"):
            self.assertEqual(v[name]["exit"],m.times[2])
            self.assertAlmostEqual(v[name]["profit"],-.00065)

    def test_short_exit_uses_ask(self):
        m=self.market()
        m.low[0]=.998
        v=dict(m.variants(m.times[0],-1,1.001))
        self.assertEqual(v["Proteção"]["exit"],m.times[1])
        self.assertAlmostEqual(v["Proteção"]["profit"],-.00015)

    def test_ambiguous_candle_charges_full_stop(self):
        m=self.market()
        m.low[0],m.high[0]=.99,1.01
        v=dict(m.variants(m.times[0],1,.999))
        self.assertTrue(all(p["reason"]=="SL" for p in v.values()))
        self.assertNotIn("piece",v["Parcial"])

    def test_partial_only_when_both_legs_fit(self):
        m=self.market()
        m.high[0]=1.002
        p=dict(m.variants(m.times[0],1,.999))["Parcial"]
        c={m.symbol:dict(minimo=1000,passo=1000,maximo=500000,alavancagem=500)}
        a,log=summarize([p],c,200,.005,100)
        self.assertEqual(a["parciais"],0)
        b,log=summarize([p],c,200,.005,10)
        self.assertEqual(b["parciais"],1)
        self.assertAlmostEqual(b["saldo"],200+log[0]["resultado"])
        self.assertGreater(b["saldo"],a["saldo"])

    def test_selection_never_reads_next_year(self):
        rows=[]
        for year in ["a","b"]:
            for extra in [0,.5]:
                for rule in ["X","Y"]:
                    good=(year=="a")==(rule=="X")
                    rows.append(dict(banca=200,minimo=10,risco_pct=.5,periodo=year,extra=extra,
                                     regra=rule,operacoes=20,retorno=1 if good else -2))
        df=pd.DataFrame(rows)
        self.assertEqual(forward(df,["a","b"]).retorno.tolist(),[-2,-2])
        df.loc[2,"retorno"]=-1
        self.assertEqual(forward(df,["a","b"]).operacoes.tolist(),[0,0])
