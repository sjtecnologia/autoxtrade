"""Offline M30 laboratory. Reads archived bars only, with no trading channel."""
import argparse
import math
from collections import defaultdict
from pathlib import Path
from itertools import product
from zoneinfo import ZoneInfo

import numpy as np
import pandas as pd

from paper.pacific import Quotes, prepare, trade, simulate, windows, SPREADS
from paper.annual import setups, END
from paper.collect_eurusd import USD_PAIRS
from paper.eurusd_lab import load_m5
from paper.lab import specs
from paper.small_account import indicators

NAMES = ("Price Action","SMC","Londres","Nova York","RSI + Bandas","EMA","Donchian","DiDi")
AUTO = "Adaptativa"
START = pd.Timestamp("2021-12-01")
YEARS = [name for name,_,_ in list(windows(5))[1:]]
ACCOUNTS = list(product((100,200),(.005,.01),(0,10,100)))


def opening(m,clock,hour):
    """First local session range, then a single closing breakout before noon."""
    # m is indexed by end of bar, so the range is known at hour:30.
    day = clock.normalize()
    first = (clock.hour==hour)&(clock.minute==30)
    eligible = (clock.hour<12)&(clock.hour>=hour)&~first
    top = m.high.where(first).groupby(day).ffill()
    bottom = m.low.where(first).groupby(day).ffill()
    side = (m.close>top).astype(int)-(m.close<bottom).astype(int)
    side = side.where(eligible,0)
    return side.where(side.ne(0).groupby(day).cumsum()==1,0)


def strategies(m,zone):
    c,h,l,o = m.close,m.high,m.low,m.open
    top,bottom = h.shift().rolling(20).max(),l.shift().rolling(20).min()
    def direction(up,down):
        return up.astype(int)-down.astype(int)
    out = {}
    out["Price Action"] = direction(
        (c.shift()>top.shift()) & (l<=top.shift()) & (c>top.shift()) & (c>o),
        (c.shift()<bottom.shift()) & (h>=bottom.shift()) & (c<bottom.shift()) & (c<o))
    # Three-bar sequence: sweep, displacement, then confirmed price imbalance.
    sweep_low = (l<bottom)&(c>bottom)
    sweep_high = (h>top)&(c<top)
    out["SMC"] = direction(
        sweep_low.shift(2,fill_value=False)&(c.shift()>h.shift(2))&(l>h.shift(2)),
        sweep_high.shift(2,fill_value=False)&(c.shift()<l.shift(2))&(h<l.shift(2)))
    server = m.index.tz_localize(ZoneInfo(zone),ambiguous="NaT",nonexistent="NaT")
    for name,city in (("Londres","Europe/London"),("Nova York","America/New_York")):
        out[name] = opening(m,server.tz_convert(city).tz_localize(None),8)
    diff = c.diff()
    up = diff.clip(lower=0).ewm(alpha=1/14,adjust=False,min_periods=14).mean()
    down = (-diff.clip(upper=0)).ewm(alpha=1/14,adjust=False,min_periods=14).mean()
    rsi = 100*up/(up+down)
    out["RSI + Bandas"] = direction(
        (rsi.shift()<30)&(c.shift()<m.bb_lower.shift())&(c>=m.bb_lower),
        (rsi.shift()>70)&(c.shift()>m.bb_upper.shift())&(c<=m.bb_upper))
    fast,slow = (c.ewm(span=n,adjust=False,min_periods=n).mean() for n in (9,21))
    out["EMA"] = direction((fast>slow)&(fast.shift()<=slow.shift()),
                           (fast<slow)&(fast.shift()>=slow.shift()))
    out["Donchian"] = direction((c>top)&(c.shift()<=top.shift()),
                                (c<bottom)&(c.shift()>=bottom.shift()))
    didi = pd.Series(0,index=m.index)
    for name,t,s,_ in setups(m):
        if name=="DiDi":
            didi.at[t] = s
    out["DiDi"] = didi
    return pd.DataFrame(out,index=m.index)


def proposals(m,zone):
    sides = strategies(m,zone)
    a = m.ATRr_14
    median = a.shift().rolling(48).median()
    allowed = ((a>0)&(a<=median*2)&(m.index.weekday<5)&
               ~((m.index.weekday==4)&(m.index.hour>=20)))
    regime = np.where(m.ADX_14>=25,"Tendência","Lateral")
    for name in NAMES:
        for i in np.flatnonzero((allowed & sides[name].ne(0)).to_numpy()):
            t = m.index[i]
            slot = (str(regime[i]),int(t.hour//6)*6)
            yield t,int(sides[name].iloc[i]),0.,float(a.iloc[i]),(name,slot)


def build(root,contracts,zone):
    pools = defaultdict(list)
    coverage = []
    for pair in USD_PAIRS:
        print("Lendo",pair,flush=True)
        f = load_m5(root/pair/f"{pair}_M5_5anos.txt",pair,completed_year=True)
        f = f[(f.index>=START)&(f.index<END)]
        counts = f.resample("MS").size()
        gaps = f.index.to_series().diff()
        if (len(counts)!=60 or counts.min()<4500 or gaps.max()>pd.Timedelta(days=5)
                or f.index[0]-START>pd.Timedelta(days=5) or END-f.index[-1]>pd.Timedelta(days=5)):
            raise ValueError(f"Histórico incompleto em {pair}")
        q = Quotes(f,contracts[pair])
        m = indicators(f,30)
        n = 0
        for item in prepare(q,proposals(m,zone)):
            t = item[0]
            n += 1
            year = t.year+int(t.month==12)
            boundary = pd.Timestamp(year,12,1)
            for spread in SPREADS:
                name = item[-1][0]
                path = trade(q,item,"ATR",3,spread,len(f))
                pools["Completo",spread,name].append((pair,path))
                if path[1]>=boundary:
                    path = trade(q,item,"ATR",3,spread,q.time.searchsorted(boundary))
                pools[f"{year-1}-{year}",spread,name].append((pair,path))
        coverage.append(dict(par=pair,velas=len(f),sinais=n,intervalos=int(sum(gaps>pd.Timedelta(minutes=5))),
                             inicio=f.index[0],fim=f.index[-1],fuso=zone))
    for paths in pools.values():
        paths.sort(key=lambda x:(x[1][0],x[0]))
    return pools,coverage


class Ledger:
    def __init__(self,paths):
        self.meta = {(pair,p[0]):p[-1] for pair,p in paths}
        self.log = []

    def writerow(self,row):
        key,pair,t,exit_at,side,units,reason,*numbers = row
        risk,pnl,balance,low = (float(v.replace(",",".")) for v in numbers)
        name,(regime,hour) = self.meta[pair,t]
        self.log.append(dict(id=key,par=pair,entrada=t,saida=exit_at,lado=side,
                        unidades=units,motivo=reason,estrategia=name,regime=regime,hora=hour,
                        risco_rs=risk,resultado=pnl,saldo=balance,minimo_m5=low))


def evaluate(paths,contracts,account,key):
    bank,risk,step = account
    journal = Ledger(paths)
    stats = simulate(paths,[p[0] for _,p in paths],contracts,bank,risk,step,True,journal,key)
    gains = sum(max(0,t["resultado"]) for t in journal.log)
    loss = sum(max(0,-t["resultado"]) for t in journal.log)
    stats.update(bruto_positivo=gains,bruto_negativo=loss,fator=gains/loss if loss else None)
    return stats,journal.log


def learn(history,year):
    """Only the previous two completed annual ledgers can influence selection."""
    prior = YEARS[YEARS.index(year)-2:YEARS.index(year)]
    if len(prior)!=2:
        raise ValueError("Dois anos anteriores necessários")
    bins = defaultdict(list)
    for label,extra,trade_row in history:
        if label in prior:
            slot = (trade_row["regime"],trade_row["hora"])
            bins[slot,trade_row["estrategia"],extra,label].append(trade_row["resultado"])
    selected,report = {},[]
    allowed = defaultdict(set)
    for slot in product(("Tendência","Lateral"),(0,6,12,18)):
        candidates = []
        for name in NAMES:
            parts = [bins[slot,name,x,y] for x in SPREADS for y in prior]
            if min(map(len,parts))>=5 and all(sum(g)>0 for g in parts):
                allowed[name].add(slot)
                candidates.append((min(sum(g)/len(g) for g in parts),name))
        best = max(candidates) if candidates else None
        if best:
            selected[slot] = best[1]
        report.append(dict(teste=year,treino=" / ".join(prior),regime=slot[0],hora=slot[1],
                           escolha=best[1] if best else "Sem entrada",pior_media=best[0] if best else None))
    return selected,report,allowed


def adaptive(pools,label,extra,selected):
    paths = [(pair,p) for name in NAMES for pair,p in pools[label,extra,name]
             if selected.get(p[-1][1])==name]
    return sorted(paths,key=lambda x:(x[1][0],x[0]))


def verdict(summary,annual,progress):
    checks = {
        "200 operações":summary["operacoes"]>=200,
        "Queda M5 até 10%":summary["queda_m5"]<=10,
        "Fator acima de 1,30":summary["fator"] is not None and summary["fator"]>1.30,
        "4 anos positivos":sum(s["retorno"]>0 for s in annual)>=4,
        "Lucro em cinco anos":summary["retorno"]>0,
        "Teste progressivo":len(progress)==3 and all(s["operacoes"]>0 for s in progress)
                               and math.prod(1+s["retorno"]/100 for s in progress)>1,
    }
    return [name for name,passed in checks.items() if not passed]


def compare(pools,contracts):
    totals,ledger,decisions,verdicts = [],[],[],[]
    for account in ACCOUNTS:
        bank,risk,step = account
        key = dict(banca=bank,risco=risk*100,minimo=str(step or "MT5"))
        print("Banca",bank,"risco",risk*100,"mínimo",key["minimo"],flush=True)
        scores,history = {},[]

        def record(paths,name,label,extra,stage):
            serial = len(totals)+1
            result,log = evaluate(paths,contracts,account,serial)
            scores[name,label,extra,stage] = result
            totals.append(dict(id=serial,**key,estrategia=name,periodo=label,extra=extra,
                               etapa=stage,**result))
            if stage=="Anual":
                history.extend((label,extra,t) for t in log)
            else:
                ledger.extend(log)

        for label in ["Completo"]+YEARS:
            for name in NAMES:
                for extra in SPREADS:
                    record(pools[label,extra,name],name,label,extra,
                           "Anual" if label!="Completo" else "Contínuo")
        for label in YEARS[2:]:
            chosen,report,allowed = learn(history,label)
            decisions.extend(dict(**key,**r) for r in report)
            for extra in SPREADS:
                for name in NAMES:
                    paths = [p for p in pools[label,extra,name] if p[1][-1][1] in allowed[name]]
                    record(paths,name,label,extra,"Progressivo")
                record(adaptive(pools,label,extra,chosen),AUTO,label,extra,"Progressivo")

        for name in NAMES:
            failed = []
            for extra in SPREADS:
                annual = [scores[name,y,extra,"Anual"] for y in YEARS]
                progress = [scores[name,y,extra,"Progressivo"] for y in YEARS[2:]]
                summary = scores[name,"Completo",extra,"Contínuo"]
                prefix = "Base" if extra==0 else "+0,5 pip"
                failed.extend(f"{prefix} · {x}" for x in verdict(summary,annual,progress))
            verdicts.append(dict(**key,estrategia=name,passou=not failed,
                                 pendencias=" | ".join(failed)))
    return tuple(pd.DataFrame(x) for x in (totals,ledger,decisions,verdicts))


def run(root,spec,out,zone):
    ZoneInfo(zone)
    contracts = specs(spec)
    pools,coverage = build(root,contracts,zone)
    totals,ledger,decisions,verdicts = compare(pools,contracts)
    out.mkdir(parents=True,exist_ok=True)
    for name,df in (("resultados",totals),("diario",ledger),("selecao",decisions),
                    ("criterios",verdicts),("cobertura",pd.DataFrame(coverage))):
        df.to_csv(out/f"{name}.csv",index=False,sep=";",decimal=",",encoding="utf-8-sig")
    page = Path(__file__).with_suffix(".html").read_text()
    for placeholder,df in (("__ROWS__",totals),("__RULES__",verdicts),("__PICKS__",decisions)):
        page = page.replace(placeholder,df.to_json(orient="records"))
    (out/"multi.html").write_text(page.replace("__ZONE__",zone))


if __name__=="__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("root",type=Path)
    parser.add_argument("spec",type=Path)
    parser.add_argument("out",type=Path)
    parser.add_argument("--zone",default="Europe/Athens")
    args = parser.parse_args()
    run(args.root,args.spec,args.out,args.zone)
