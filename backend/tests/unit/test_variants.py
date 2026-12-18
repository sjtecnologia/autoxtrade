from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
import pandas as pd
from paper.variants import Schedule, allowed, context, trail


class VariantTest(unittest.TestCase):
    def test_calendar_requires_prior_observation_and_correct_currencies(self):
        with TemporaryDirectory() as root:
            path = Path(root)/"events"
            path.write_text("2026.12.14 09:59:00|EUR,T,2026.12.14 10:30|OK\n"
                            "2026.12.14 10:00:00|USD,D,2026.12.14 00:00|OK\n"
                            "2026.12.14 10:05:00|BAD\n")
            gb = Schedule(path, "GBPUSD.sd")
            eu = Schedule(path, "EURUSD.sd")
            t = pd.Timestamp("2026-12-14 10:00")
            self.assertEqual(gb.status(t), "clear")
            self.assertEqual(eu.status(t), "blocked")
            self.assertEqual(gb.status(t+pd.Timedelta(minutes=10)), "blocked")
            self.assertEqual(eu.status(t+pd.Timedelta(minutes=21)), "missing")
            for profile in ("M30_Controle","M30_Noticias"):
                self.assertFalse(allowed(profile,dict(news="missing"),"sell"))
            self.assertTrue(allowed("M30_Controle",dict(news="blocked"),"buy"))
            self.assertFalse(allowed("M30_Noticias",dict(news="blocked"),"buy"))

    def test_levels_exclude_breakout_and_future(self):
        d=pd.DataFrame(dict(low=[90]*22, high=[110]*20+[115,130], close=[109]*20+[111,120],
                            ATRr_14=[2]*22, ma20=range(22), ADX_14=[26]*22))
        r=context(d)[20]
        self.assertEqual(r["resistance"],110)
        self.assertEqual(r,context(d.iloc[:21])[20])
        self.assertTrue(allowed("M30_Completa",r,"buy"))
        self.assertFalse(allowed("M30_Completa",r,"sell"))
        d.loc[20,"close"]=109
        self.assertFalse(allowed("M30_SR",context(d)[20],"buy"))
        d.loc[20,"ADX_14"]=24
        self.assertEqual(context(d)[20]["regime"],0)

    def test_trailing_never_loosens(self):
        for sign in (1,-1):
            stop=100-sign*10
            self.assertEqual(trail(stop,100,sign,10,100+4*sign,1),stop)
            moved=trail(stop,100,sign,10,100+6*sign,2)
            self.assertEqual(moved,100+2*sign)
            self.assertEqual(trail(moved,100,sign,10,100+5*sign,3),moved)
