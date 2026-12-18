from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
import numpy as np
import pandas as pd
from paper import lab


class LabTest(TestCase):
    contracts = {p:dict(minimo=1000,passo=1000,maximo=5000000,alavancagem=500,
                        spread_pips=1.5,compra=-8,venda=4) for p in lab.USD_PAIRS}

    def path(self, t, pl=-.001, end=None):
        return dict(entry=pd.Timestamp(t),exit=pd.Timestamp(end or t),price=1.,risk=.001,
                    profit=np.float64(pl),symbol="EURUSD.sd",profile="D",reason="SL",side="buy")

    def test_minimum_and_sizing(self):
        paths=[self.path("2026-01-02",.01),self.path("2026-01-03")]
        self.assertEqual(lab.replay(paths,self.contracts,100,.01,0)[0]["recusas"],2)
        info,log=lab.replay(paths,self.contracts,100,.01,10)
        self.assertEqual([x["unidades"] for x in log],[200,220])
        self.assertEqual(info["ganhos"],1)

    def test_exit_day_and_week(self):
        paths=[self.path("2026-01-02",-.05,"2026-01-05"), self.path("2026-01-04"),
               self.path("2026-01-05 01:00"),self.path("2026-01-06"),self.path("2026-01-12")]
        info,log=lab.replay(paths,self.contracts,100,.01,10)
        self.assertEqual((info["conflitos"],info["pausas"],len(log)),(1,2,2))

    def test_daily_resume(self):
        paths=[self.path("2026-01-05",-.0021),self.path("2026-01-05 01:00"),self.path("2026-01-06")]
        info,log=lab.replay(paths,self.contracts,100,.01,10)
        self.assertEqual((info["pausas"],len(log)),(1,2))

    def test_mc_and_empty(self):
        start = pd.Timestamp("2023-12-01")
        m,mc=lab.statistics([],100,start,lab.END)
        self.assertEqual(len(m),36)
        self.assertIsNone(mc["perda_pct"])
        trades=[dict(saida="2024-02-01",saldo=80.)]
        m,mc=lab.statistics(trades,100,start,lab.END)
        self.assertAlmostEqual(m[2]["retorno_pct"],-20)
        self.assertEqual(mc,lab.statistics(trades,100,start,lab.END)[1])
        self.assertTrue(0<mc["perda_pct"]<100)

    def test_report(self):
        with TemporaryDirectory() as tmp:
            paths=[self.path("2026-01-01",.002)]
            out=Path(tmp)
            lab.report({0:paths,.5:paths},self.contracts,[],3,out)
            self.assertEqual(len(pd.read_csv(out/"cenarios.csv",sep=";")),36)
            self.assertNotIn("__DATA__",(out/"painel.html").read_text())

    def test_specs(self):
        with TemporaryDirectory() as tmp:
            path=Path(tmp)/"spec.csv"
            frame=pd.DataFrame.from_dict(self.contracts,orient="index")
            frame.to_csv(path,index_label="par",sep=";")
            self.assertEqual(lab.specs(path),self.contracts)
            frame.iloc[:-1].to_csv(path,index_label="par",sep=";")
            with self.assertRaises(ValueError):
                lab.specs(path)
