from unittest import TestCase
import numpy as np
import pandas as pd

from paper.elite import (benchmark, bootstrap, eligible, simulate, Journal,
                         monthly, PAIRS)


class EliteTests(TestCase):
    def test_benchmark_missing_and_duplicate(self):
        rates=[dict(data="01/01/2025",valor="1.0"),dict(data="01/02/2025",valor="2.0")]
        window=pd.Timestamp("2025-01-01"),pd.Timestamp("2025-03-01")
        self.assertAlmostEqual(benchmark(rates,*window),3.02)
        self.assertIsNone(benchmark(rates[1:],*window))
        self.assertIsNone(benchmark(rates+rates,*window))

    def test_resampling(self):
        self.assertEqual(bootstrap([.02]*29),{})
        x=bootstrap([-.01]*31,100)
        self.assertEqual(x["perdas_seguidas_p95"],31)
        self.assertEqual(x["negativos_pct"],100)
        self.assertAlmostEqual(x["queda_p95"],100*(1-.99**31))
        r=[.02,-.01]*30
        self.assertEqual(bootstrap(r),bootstrap(r))

    def test_schedule_and_range(self):
        for n in ("Controle","Notícias"):
            self.assertFalse(eligible([(True,1.4,"missing")],True,1.5,n))
            self.assertFalse(eligible([(True,1.6,"clear")],True,1.5,n))
            self.assertFalse(eligible([(False,1.4,"clear")],True,1.5,n))
            self.assertTrue(eligible([(True,1.4,"clear")],True,1.5,n))
        self.assertFalse(eligible([(True,1.4,"blocked")],True,1.5,"Notícias"))
        self.assertTrue(eligible([(True,1.4,"blocked")],True,1.5,"Controle"))

    def test_cut_risk_only_after_loss(self):
        t=pd.date_range("2025-01-06",periods=2,freq="7D")
        c={PAIRS[0]:dict(minimo=1,passo=1,maximo=100000,alavancagem=500)}
        seq=[(PAIRS[0],(d,d,1.,.005,np.array([-.04]),"stop",1,None)) for d in t]
        for adaptive,units in ((True,48),(False,96)):
            j=Journal(100)
            simulate(seq,t,c,100,.005,1,True,j,adaptive=adaptive)
            self.assertEqual([x["unidades"] for x in j.rows],[100,units])
            m=monthly(j.rows,t[0],pd.Timestamp("2025-03-01"))
            self.assertAlmostEqual(100*(1+m.iloc[0]),j.balance)
            self.assertEqual(m.iloc[1],0)

    def test_choice_ignores_validation_correlation(self):
        from paper.elite import selection
        data=pd.DataFrame([dict(banca=200,minimo=10,periodo="Validação",grupo=name,
                     vol=1.5,alvo=4,adaptativo=True,agenda="Sem agenda",extra=0,
                     operacoes=60,retorno=r,queda_m5=3) for name,r in [("Dupla",-2),("Dupla H4",12)]])
        corr=pd.DataFrame([dict(banca=200,minimo=10,periodo=period,par=name,ativos=13,
                         extra=0,correlacao=value) for period,name,value in [
                        ("Desenvolvimento","NZD livre",.2),("Desenvolvimento","NZD H4",-.8),
                        ("Validação","NZD H4",0.)]])
        self.assertEqual(selection(data,corr).iloc[0].retorno_validacao,-2)
        corr.loc[0,"ativos"]=3
        self.assertEqual(selection(data,corr).iloc[0].escolha,"Cobertura insuficiente")
