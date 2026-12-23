from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest import TestCase

import numpy as np
import pandas as pd

from paper.markets_v4 import calendar, news_mask, monte, direction, select, windows, prepare


class ResearchTests(TestCase):
    def test_untimed_and_timed_news(self):
        index = pd.date_range("2025-03-01",periods=192,freq="15min")
        events = pd.DataFrame({"time":[index[12],index[112]],"mode":["T","D"]})
        mask = news_mask(index,events)
        self.assertEqual(np.flatnonzero(mask[:96]).tolist(),list(range(10,15)))
        self.assertTrue(mask[96:].all())

    def test_calendar_gap(self):
        with TemporaryDirectory() as folder:
            p = Path(folder)
            self.assertIsNone(calendar(p))
            (p/"news.csv").write_text("time;mode\n2024.01.01 00:00;T\nEND;OK\n")
            self.assertIsNone(calendar(p))

    def test_only_closed_bars(self):
        ix = pd.date_range("2025-01-01",periods=500,freq="15min")
        f = pd.DataFrame(dict(close=np.arange(500)+100.),index=ix)
        for hours in (1,4):
            self.assertEqual(direction(f,hours).iloc[400],1)
            changed=f.copy()
            changed.iloc[400:,0]=1
            self.assertEqual(direction(changed,hours).iloc[400],1)

    def test_signal_invariance(self):
        ix=pd.date_range("2024-03-01",periods=720,freq="15min")
        rng=np.random.default_rng(10)
        x=100+rng.normal(size=720).cumsum()
        f=pd.DataFrame(dict(open=x,close=x,high=x+1,low=x-1,volume=rng.integers(10,80,len(x)),spread=2),index=ix)
        c=SimpleNamespace(asset="BTCUSD",point=.01,tick=.01,spread=.03)
        a=prepare(f,c,None,"Europe/Athens")[1]
        f.iloc[620:,:4]+=50
        b=prepare(f,c,None,"Europe/Athens")[1]
        pd.testing.assert_frame_equal(a.iloc[:621],b.iloc[:621])
        self.assertEqual(len(a.columns),6)

    def test_no_winner(self):
        df=pd.DataFrame(dict(perfil="teste",modelo="MT5",banca=200,risco_pct=1,
            spread=[1.,1.5],retorno=[2.,-1.],operacoes=100,queda=5.,pernoites=0,cobertura=True))
        self.assertTrue(select(df).empty)
        df.loc[1,"retorno"]=1
        self.assertEqual(select(df).iloc[0].pior,1)
        self.assertTrue(select(df.iloc[:1]).empty)

    def test_walk(self):
        a,b,c,d=list(windows())
        self.assertEqual(a[3],b[2])
        self.assertEqual(c[3],d[2])
        self.assertEqual(b[3],d[2])

    def test_bootstrap(self):
        rows=[{"resultado":-1.}]*60
        self.assertFalse(monte(rows[:49],100))
        self.assertEqual(monte(rows,100)["perda_pct"],100)
        self.assertEqual(monte(rows,100)["metade_pct"],100)
