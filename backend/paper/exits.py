"""Offline DiDi M30 exit study using the frozen lab files only."""
import argparse
from collections import defaultdict
import math
from pathlib import Path

import numpy as np
import pandas as pd

from paper.annual import END, Market, setups
from paper.collect_eurusd import USD_PAIRS
from paper.eurusd_lab import load_m5
from paper.lab import replay, specs
from paper.small_account import Costs, PIP, indicators, rollover

HOURS = (4, 8, 12, 24, 48)
BASE = "Original 3R"
RULES = [BASE, *(f"{h}h" for h in HOURS), "Sexta", "Proteção", "ATR", "Reversão", "Parcial"]


def first(test):
    return int(test.argmax()) if test.any() else None


class Study(Market):
    def __init__(self, frame, pair, costs, extra, floor, data):
        super().__init__(frame, pair, costs, split=END)
        self.ask = np.maximum(self.ask, floor*PIP) + extra*PIP
        self.times = frame.index
        self.atr = data.ATRr_14.reindex(self.times, method="ffill").to_numpy()
        self.reverse = {}
        for side, opposite in ((1,"sell"),(-1,"buy")):
            flags = data[f"didi_{opposite}_signal"] & data[f"dmi_{opposite}"]
            self.reverse[side] = data.index[flags]

    def variants(self, stamp, sign, stop):
        base = self.path(stamp,sign,stop,3.)
        if not base:
            return
        base["profile"] = "DiDi M30"
        yield BASE,base
        i,j = self.positions[stamp], self.positions[base["exit"]]
        slip = self.costs.slip_pips*PIP
        entry = base["price"]
        R = sign*(entry-stop)
        window = slice(i,j+1)
        # Signed prices let both directions share the same adverse-gap logic.
        if sign>0:
            opened,low,high = self.open[window],self.low[window],self.high[window]
        else:
            ask = self.ask[window]
            opened,low,high = (-a[window]-ask for a in (self.open,self.high,self.low))
        origin = sign*entry

        def close(k, price, reason):
            t = self.times[i+k]
            profit = price-origin-slip+rollover(stamp,t,sign,self.costs)
            return dict(base,exit=t,profit=profit,reason=reason)

        def timed(when,reason):
            k = self.times.searchsorted(when)-i
            if k>j-i:
                return base
            if k==j-i and (opened[k]<=sign*stop or opened[k]>=origin+3*R):
                return base
            return close(k,opened[k],reason)

        for h in HOURS:
            yield f"{h}h", timed(stamp+pd.Timedelta(hours=h),"prazo")
        if stamp.weekday()!=4 or stamp.hour<20:
            # Friday wall clock; if the session closed early use the next available open.
            deadline = stamp.normalize()+pd.Timedelta(days=(4-stamp.weekday())%7,hours=20)
            yield "Sexta",timed(deadline,"sexta")
        rev = self.reverse[sign]
        idx = rev.searchsorted(stamp,side="right")
        yield "Reversão",timed(rev[idx],"reversao") if idx<len(rev) else base

        # New protective stops become active only on the following M5 candle.
        hit = first(high>=origin+R)
        protected = partial = base
        if hit is not None and (hit<j-i or base["reason"]!="SL"):
            after = first(low[hit+1:]<=origin)
            if after is not None:
                k = hit+1+after
                protected = close(k,min(opened[k],origin),"protecao")
            piece = close(hit,origin+R,"parcial")
            partial = dict(base,piece=piece)
        yield "Proteção",protected
        yield "Parcial",partial

        # Tighten a 2 ATR stop after 1R. ATR comes from closed M30 candles only.
        trail = base
        if hit is not None and hit<j-i:
            levels = np.maximum.accumulate(high[hit:-1]-2*self.atr[i+hit:j])
            levels = np.maximum(levels,sign*stop)
            after = first((levels>sign*stop) & (low[hit+1:]<=levels))
            if after is not None:
                k = hit+1+after
                trail = close(k,min(opened[k],levels[after]),"atr")
        yield "ATR",trail


def study_pair(frame,pair,contract,start,pools,capital):
    data = indicators(frame,30)
    signals = [(t,s,stop) for name,t,s,stop in setups(data)
               if name=="DiDi" and math.isfinite(stop) and stop>0]
    costs = Costs(long_points=contract["compra"],short_points=contract["venda"])
    windows = [("Completo", start, END)]
    for year in range(start.year,END.year):
        left = pd.Timestamp(year,12,1)
        windows.append((f"{year}-{year+1}",left,left+pd.DateOffset(years=1)))
    for label,left,right in windows:
        chunk = frame[(frame.index>=left)&(frame.index<right)]
        for extra in (0.,.5):
            market = Study(chunk,pair,costs,extra,contract["spread_pips"],data)
            for t,s,stop in signals:
                if t not in market.positions:
                    continue
                for name,path in market.variants(t,s,stop):
                    pools[label,extra,name].append(path)
                    if label=="Completo" and name==BASE and extra==0:
                        units = contract["minimo"]
                        capital.append(dict(par=pair,entrada=str(t),
                            risco_lote=5*units*path["risk"],
                            margem=5*units*path["price"]/contract["alavancagem"]))


def summarize(paths,contracts,initial,risk,step):
    summary,log = replay(paths,contracts,initial,risk,step)
    hours = [(pd.Timestamp(t["saida"])-pd.Timestamp(t["entrada"])).total_seconds()/3600 for t in log]
    summary.update(retorno=100*(summary["saldo"]/initial-1),
                   horas_media=np.mean(hours) if hours else None,horas_max=max(hours,default=None),
                   parciais=sum(t.get("parcial",0)>0 for t in log))
    return summary,log


def forward(df,periods):
    """Choose on the prior year only. Abstain if either spread failed."""
    rows = []
    for (bank,step,risk),group in df.groupby(["banca","minimo","risco_pct"],sort=False):
        for prior,test in zip(periods,periods[1:]):
            candidates = group[group.periodo==prior].groupby("regra").agg(
                worst=("retorno","min"),n=("operacoes","min"))
            valid = candidates[(candidates.n>=20)&(candidates.worst>0)]
            winner = valid.worst.idxmax() if len(valid) else None
            for extra in (0.,.5):
                after = group[(group.periodo==test)&(group.regra==winner)&(group.extra==extra)]
                rows.append(dict(banca=bank,minimo=step,risco_pct=risk,extra=extra,
                                 treino=prior,teste=test,regra=winner or "Sem entrada",
                                 retorno=after.iloc[0].retorno if winner else 0.,
                                 operacoes=after.iloc[0].operacoes if winner else 0))
    return pd.DataFrame(rows)


def run(root,spec,out,years):
    contracts = specs(spec)
    start = END-pd.DateOffset(years=years)
    pools,capital = defaultdict(list),[]
    for pair in USD_PAIRS:
        print("DiDi M30 ·",pair,flush=True)
        frame = load_m5(root/pair/f"{pair}_M5_{years}anos.txt",pair,completed_year=True)
        frame = frame[(frame.index>=start)&(frame.index<END)]
        counts = frame.resample("MS").size()
        if len(counts)!=years*12 or counts.min()<4500 or frame.index.to_series().diff().max()>pd.Timedelta(days=5):
            raise ValueError(f"Histórico insuficiente em {pair}")
        study_pair(frame,pair,contracts[pair],start,pools,capital)
    if not capital:
        raise ValueError("Sem sinais válidos. Confira os indicadores.")
    rows,ledger = [],[]
    periods = ["Completo"]+[f"{y}-{y+1}" for y in range(start.year,END.year)]
    for period in periods:
        for extra in (0.,.5):
            for rule in RULES:
                paths = sorted(pools[period,extra,rule],key=lambda p:(p["entry"],p["symbol"]))
                for initial in (200,100):
                    for step in (0,10,100):
                        for risk in (.005,.01,.0025):
                            key = dict(id=len(rows)+1,periodo=period,extra=extra,regra=rule,
                                       banca=initial,minimo=step or "MT5",risco_pct=risk*100)
                            summary,log = summarize(paths,contracts,initial,risk,step)
                            rows.append(dict(**key,**summary))
                            if period=="Completo":
                                ledger.extend(dict(id=key["id"],**t) for t in log)
    out.mkdir(exist_ok=True,parents=True)
    df = pd.DataFrame(rows)
    cap = pd.DataFrame(capital)
    for rate in (.25,.5,1):
        cap[f"capital_{rate}pct"] = np.maximum(cap.margem,cap.risco_lote*100/rate)
    walk = forward(df,periods[1:])
    for name,table in (("progressivo",walk),("comparativo",df),("diario",pd.DataFrame(ledger)),("capital",cap)):
        table.to_csv(out/f"{name}.csv",index=False,encoding="utf-8-sig",sep=";",decimal=",")
    template = Path(__file__).with_suffix(".html").read_text()
    (out/"saidas.html").write_text(template.replace("__DATA__",df.to_json(orient="records")).replace("__WALK__",walk.to_json(orient="records")))


if __name__=="__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("root",type=Path)
    parser.add_argument("spec",type=Path)
    parser.add_argument("out",type=Path)
    parser.add_argument("years",type=int,choices=(3,4,5))
    args = parser.parse_args()
    run(args.root,args.spec,args.out,args.years)
