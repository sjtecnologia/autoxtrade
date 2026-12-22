from unittest import TestCase
import pandas as pd
import numpy as np
from paper.pacific import Quotes, prepare, trade, simulate, walk, windows, designs

CONTRACT=dict(minimo=1000,passo=1000,maximo=500000,alavancagem=500,spread_pips=1.3,compra=-2,venda=1)


class PacificTest(TestCase):
    def path(self,side=1,mode="ATR",extra=0,start="2026-01-05 10:00",changes=(),end=12):
        frame=pd.DataFrame(dict(open=1.,low=.99999,high=1.00001,close=1.),
                           index=pd.date_range(start,periods=12,freq="5min"))
        for i,field,value in changes:
            frame.loc[frame.index[i],field]=value
        q=Quotes(frame,CONTRACT)
        item=list(prepare(q,[(frame.index[0],side,1-side*.005,.0005,set())]))[0]
        return trade(q,item,mode,3,extra,end)

    def test_extra_spread_both_directions(self):
        for s in (1,-1):
            self.assertAlmostEqual(self.path(s)[4][-1],-.00015*5)
            self.assertAlmostEqual(self.path(s,extra=.5)[4][-1],-.00020*5)

    def test_progression_is_delayed(self):
        p=self.path(mode="Progressivo",changes=[(0,"high",1.0024)])
        self.assertEqual(p[5],"stop")
        self.assertEqual(p[1]-p[0],pd.Timedelta(minutes=5))
        self.assertAlmostEqual(p[4][-1],-.00015*5)

    def test_stop_priority_and_short_gap(self):
        p=self.path(changes=[(0,"high",1.01),(0,"low",.99)])
        self.assertEqual(p[5],"stop")
        p=self.path(-1,changes=[(2,"open",1.004),(2,"high",1.004)])
        self.assertLess(p[4][-1],-p[3])

    def test_friday_exit_at_open_and_end_boundary(self):
        p=self.path(start="2026-01-09 19:30",changes=[(6,"low",.99)])
        self.assertEqual(p[5],"sexta")
        self.assertEqual(p[1].hour,20)
        p=self.path(changes=[(6,"low",.99)],end=6)
        self.assertEqual(p[5],"fim")
        self.assertEqual(len(p[4]),6)

    def test_portfolio_limits_and_marks(self):
        p=self.path(changes=[(1,"low",.9994),(1,"close",.9994)])
        paths=[("a",p),("b",p)]
        times=[p[0]]*2
        c=dict(a=CONTRACT,b=CONTRACT)
        info=simulate(paths,times,c,200,.01,100,False)
        self.assertEqual(info["conflitos"],1)
        self.assertGreater(info["queda_m5"],info["queda"])
        self.assertEqual(simulate(paths,times,c,200,.01,0,False)["recusas"],2)

    def test_pause_after_third_loss(self):
        paths=[("a",self.path(start=f"2026-01-05 {h}:00")) for h in range(10,15)]
        t=[p[0] for _,p in paths]
        stats=simulate(paths,t,dict(a=CONTRACT),200,.01,10,True)
        self.assertEqual((stats["operacoes"],stats["bloqueios"]),(3,2))

    def test_past_only_and_abstention(self):
        rows=[]
        for label,_,_ in list(windows(3))[1:]:
            for extra in (0,.5):
                for stop in ("ATR","Original"):
                    win=(label!="2025-2026")==(stop=="ATR")
                    rows.append(dict(periodo=label,stop=stop,extra=extra,grupo="Dupla",banca=200,
                                     risco=1,minimo="100",alvo=3,filtro="Todos",operacoes=20,
                                     retorno=1 if win else -1,queda_m5=2))
        df=pd.DataFrame(rows)
        self.assertTrue((walk(df,3).retorno==-1).all())
        df.loc[2,"operacoes"]=19
        self.assertFalse(walk(df,3).selecionada.any())
        self.assertEqual(sum(len(f) for _,_,f in designs()),28)
