from unittest import TestCase

import pandas as pd

from paper.focus import (CUT, GBP, PERIODS, SPREADS, Quotes, bars,
                         compare, paths_for, prepare, profiles, trade)

SPEC = dict(spread_pips=1.3,compra=-1.,venda=2.)


def frame(start,count):
    return pd.DataFrame(dict(open=1.,high=1.,low=1.,close=1.,volume=1.),
                        index=pd.date_range(start,periods=count,freq="5min"))


def setup(f,side=1):
    q = Quotes(f,SPEC)
    p = next(prepare(q,[(q.time[0],side,1-side*.002,.0005,None)]))
    return q,p


class FocusTests(TestCase):
    def test_closed_only(self):
        f = frame("2025-01-07",288)
        self.assertEqual(bars(f,1440).timestamp.iloc[0],pd.Timestamp("2025-01-08"))
        self.assertTrue(bars(f.iloc[:250],1440).empty)
        self.assertEqual(len(bars(f.iloc[1:],60)),23)
        self.assertEqual(bars(f,30).timestamp.iloc[0],f.index[6])

    def test_trailing_is_delayed_and_locks_gain(self):
        f = frame("2025-01-07 10:00",4)
        f.loc[f.index[0],["high","close"]]=[1.0014,1.0012]
        f.loc[f.index[1],["open","high"]]=[1.0012,1.0013]
        q,p = setup(f)
        path = trade(q,p,"Movel",4,0,4)
        self.assertEqual(path[1],f.index[1])
        self.assertEqual(path[5],"stop")
        self.assertAlmostEqual(path[4][-1],(.00025-.00001)*5)

    def test_short_trails_peak(self):
        f = frame("2025-01-07 10:00",4)
        f.loc[f.index[0],["low","close"]]=[.99736,.998]
        f.loc[f.index[1],["open","low"]]=[.998,.998]
        q,p = setup(f,-1)
        path = trade(q,p,"Movel",4,0,4)
        self.assertEqual(path[1],f.index[1])
        self.assertAlmostEqual(path[4][-1],(.001-.00001)*5)

    def test_filter_at_midnight(self):
        q,p=setup(frame("2025-01-07",5))
        for profile in profiles("DiDi"):
            paths,filters=paths_for({GBP:q},{GBP:[p]},profile,0)
            self.assertEqual(filters["Validação"],int(profile[-1] is not None))
            self.assertEqual(len(paths["Completo"]),int(profile[-1] is None))

    def test_cut_prevents_future_profit(self):
        f=frame("2024-11-28 12:00",3)
        f.index=pd.DatetimeIndex([f.index[0],f.index[1],CUT+pd.Timedelta(days=1)])
        f.loc[f.index[-1],["open","high"]]=1.01
        q,p=setup(f)
        paths,_=paths_for({GBP:q},{GBP:[p]},profiles("Londres")[1],0)
        self.assertEqual(paths["Desenvolvimento"][0][1][5],"fim")
        self.assertEqual(paths["Completo"][0][1][5],"alvo")
        self.assertFalse(paths["Validação"])

    def test_stress_can_veto(self):
        rows=pd.DataFrame([dict(estrategia="DiDi",tempo="H4",perfil="Móvel",alvo=4,banca=100,
            risco=1,minimo="10",operacoes=50,retorno=5,queda_m5=9,saldo=105,recusas=0,
            filtrados=0,periodo=period,extra=extra) for period,_,_ in PERIODS for extra in SPREADS])
        self.assertTrue(compare(rows).consistente.iloc[0])
        rows.loc[5,"retorno"]=-1
        self.assertFalse(compare(rows).consistente.iloc[0])
