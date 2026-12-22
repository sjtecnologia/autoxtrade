from types import SimpleNamespace
from unittest import TestCase

import numpy as np
import pandas as pd

from paper.markets import simulate, ranking
from paper.markets_grid import grid, thresholds


class GridTests(TestCase):
    def setUp(self):
        self.m=SimpleNamespace(c=SimpleNamespace(minimum=.01,step=.01,maximum=50),
                               time=pd.date_range("2025-03-05 10:00",periods=10,freq="30min"))
        self.params=dict(ativo="EURUSD",simbolo="EURUSD.sd",regra="Regime",periodo="Completo",spread=1.)
        self.paths=[(0,1,1,55.,100.,np.array([-10.,70.]),"alvo",False),
                    (1,2,-1,55.,100.,np.array([-10.,-55.]),"stop",True),
                    (3,4,-1,60.,100.,np.array([20.,-60.]),"stop",True)]

    def test_previous_engine_agrees(self):
        r,_=grid(self.m,self.paths,self.params,True,83,3)
        self.assertEqual(len(r),54)
        for row in r:
            if row["modelo"]=="MT5" and row["risco_pct"]==.5 and row["banca"] in (100,200):
                old=simulate(self.m,self.paths,row["banca"])
                for field in ("saldo","retorno","queda","operacoes","recusas","duplas","ganhos"):
                    self.assertAlmostEqual(row[field],old[field])

    def test_fractional_separation(self):
        rows,logs=grid(self.m,self.paths,self.params,True,83,3)
        low=[r for r in rows if r["risco_pct"]==.25 and r["banca"]==100]
        self.assertEqual([r["operacoes"] for r in low],[0,2,2])
        self.assertEqual([r["minimo"] for r in low],[.01,.001,.0001])
        for x in logs:
            self.assertLessEqual(x["risco"],1.01)
            self.assertEqual(x["banca"],200)

    def test_thresholds_nearest_rank(self):
        data=np.zeros((4,19))
        data[:,2]=[1.,2.,3.,4.]
        data[:,3]=[0.,0.,0.,500.]
        self.assertEqual(thresholds(data,.01,1.),(100,200,300,500))
        self.assertEqual(thresholds(data[:0],.01,1.),(None,)*4)

    def test_rank_without_peeking(self):
        rows=[]
        for rule,train,val in [("A",5,-8),("B",4,40)]:
            rows.append(dict(ativo="X",regra=rule,banca=100,modelo="MT5",risco_pct=.5,
                Desenvolvimento_ok=True,Desenvolvimento_operacoes=60,Desenvolvimento_stress_operacoes=55,
                Desenvolvimento_queda=9,Desenvolvimento_stress_queda=10,Desenvolvimento_retorno=train,
                Desenvolvimento_stress_retorno=train,Validação_ok=True,Validação_operacoes=60,
                Validação_stress_operacoes=50,Validação_retorno=val,Validação_stress_retorno=val,
                Validação_selic=10))
        chosen=ranking(pd.DataFrame(rows))
        self.assertEqual(chosen.regra.tolist(),["A"])
        self.assertEqual(chosen.excesso_selic_pp.iloc[0],-18)
        rows[0]["Validação_ok"]=False
        failed=ranking(pd.DataFrame(rows))
        self.assertEqual(failed.regra.tolist(),["A"])
        self.assertTrue(pd.isna(failed.posicao.iloc[0]))
