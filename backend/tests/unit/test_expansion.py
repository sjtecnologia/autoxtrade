from unittest import TestCase
import numpy as np
import pandas as pd

from paper.expansion import Quotes, prepare, path, capital, account, trend, simulate, split

PAIR="GBPUSD.sd"
CONTRACT={PAIR:dict(minimo=1000,passo=1000,maximo=500000,alavancagem=500,spread_pips=1.3,compra=-2,venda=1)}


class ExpansionTests(TestCase):
    def setUp(self):
        self.f=pd.DataFrame(dict(open=1.,low=.99995,high=1.0002,close=1.,volume=1.),
                            index=pd.date_range("2026-01-05 10:00",periods=6,freq="5min"))

    def item(self,side=1):
        q=Quotes(self.f,CONTRACT[PAIR])
        stop=.99914 if side>0 else 1.00099
        return q,next(prepare(q,[(q.time[0],side,stop,.0008,{"Livre"})]))

    def test_partial_locks_half_and_exits_gap(self):
        self.f.loc[self.f.index[0],"high"]=1.0015
        q,i=self.item()
        p=path(q,i,4,0,6,"Parcial")
        self.assertEqual(p[1],q.time[1])
        self.assertAlmostEqual(p[4][-1],(.00099-.00015)*2.5)
        self.assertAlmostEqual(p[3],.00101*5)

    def test_short_collision_stop_first(self):
        self.f.loc[self.f.index[0],["high","low"]]=[1.003,.995]
        q,i=self.item(-1)
        p=path(q,i,4,0,6,"Parcial")
        self.assertEqual(p[5],"stop")
        self.assertAlmostEqual(p[4][-1],-p[3])

    def test_partial_volume_and_capital(self):
        q,i=self.item()
        seq=[(PAIR,path(q,i,4,0,6,"Parcial"))]
        c,step=account(CONTRACT,"MT5",True)
        self.assertEqual(c[PAIR]["minimo"],2000)
        self.assertEqual(account(CONTRACT,"Cent",True)[1],20)
        self.assertEqual(CONTRACT[PAIR]["minimo"],1000)
        self.assertAlmostEqual(capital(seq,c,.005,step)[0],2020,delta=.011)
        self.assertEqual(simulate(seq,[i[0]],c,200,.005,step,True)["recusas"],1)

    def test_close_only_trend(self):
        f=pd.concat([self.f]*200,ignore_index=True)
        f.index=pd.date_range("2026-01-01",periods=len(f),freq="5min")
        f["close"]=np.arange(len(f))
        times=pd.DatetimeIndex([f.index[-2]])
        self.assertEqual(trend(f,240,times)[0],1)
        f.loc[f.index[-1],"close"]=-1000000
        self.assertEqual(trend(f,240,times)[0],1)

    def test_boundary_and_conflict(self):
        q,i=self.item()
        part=split(q,[i],4,0,"Fixa",[("A",q.time[0],q.time[3])])["A"][0]
        self.assertEqual(part[1],q.time[2])
        stats=simulate([(PAIR,part)]*2,[part[0]]*2,CONTRACT,200,.005,10,True)
        self.assertEqual((stats["operacoes"],stats["conflitos"]),(1,1))
