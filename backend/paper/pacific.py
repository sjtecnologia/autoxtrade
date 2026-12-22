"""Offline comparison of weekly DiDi M30 portfolios. No order interface."""
import argparse
import csv
import math
from bisect import bisect_right
from pathlib import Path

import numpy as np
import pandas as pd

from paper.annual import END, setups
from paper.collect_eurusd import USD_PAIRS
from paper.eurusd_lab import load_m5
from paper.lab import specs, DAY, WEEK
from paper.small_account import indicators, PIP

AUD, NZD = "AUDUSD.sd", "NZDUSD.sd"
GROUPS = {"AUD": (AUD,), "NZD": (NZD,), "Dupla": (AUD,NZD), "Quatro": USD_PAIRS}
TARGETS = (1,1.5,2,2.5,3,4)
FILTERS = ("H1","H4","Volatilidade","Barreira","Volume","07-12","12-17","17-22","Conjunto")
STOPS = ("Original","ATR","Progressivo")
SPREADS = (0.,.5)


def signals(frame):
    m = indicators(frame,30)
    flags = {}
    for label,minutes in (("H1",60),("H4",240)):
        higher = indicators(frame,minutes)
        slope = np.sign(higher.ma20.diff(5))
        flags[label] = slope.reindex(m.index,method="ffill",tolerance=pd.Timedelta(minutes=minutes-1))
    atr = m.ATRr_14
    ratio = atr / atr.shift().rolling(48).median()
    volume = m.volume > m.volume.shift().rolling(20).median()
    top, bottom = m.high.shift().rolling(20).max(), m.low.shift().rolling(20).min()
    for name,t,side,stop in setups(m):
        if name!="DiDi" or t.weekday()>4 or (t.weekday()==4 and t.hour>=20):
            continue
        a = float(atr[t])
        if not (0<a<math.inf and 0<stop<math.inf):
            continue
        checks = {k for k,s in flags.items() if s[t]==side}
        if .75<=ratio[t]<=1.5:
            checks.add("Volatilidade")
        if volume[t]:
            checks.add("Volume")
        gap = top[t]-m.close[t] if side==1 else m.close[t]-bottom[t]
        if gap<=0 or gap>=a:
            checks.add("Barreira")
        if set(FILTERS[:5])<=checks:
            checks.add("Conjunto")
        for h in (7,12,17):
            if h<=t.hour<h+5:
                checks.add(f"{h:02}-{h+5:02}")
        yield t,side,stop,a,checks


class Quotes:
    def __init__(self,frame,contract):
        self.time = frame.index
        self.c = contract
        self.o,self.h,self.l,self.close = frame[["open","high","low","close"]].to_numpy().T
        hour = self.time.hour.to_numpy()
        schedule = np.where((hour==0)|(hour==23),3.,np.where((hour>=7)&(hour<20),1.3,1.8))
        self.width = np.maximum(schedule,contract["spread_pips"])*PIP
        dates = pd.date_range(self.time[0].normalize(),self.time[-1].normalize())
        weights = np.array([1,1,3,1,1,0,0])[dates.weekday]
        self.nights = np.r_[0,weights.cumsum()][(self.time.normalize()-dates[0]).days]


def prepare(q,items):
    for t,side,original,atr,checks in items:
        i = q.time.searchsorted(t)
        if i>=len(q.time) or q.time[i]!=t:
            continue
        friday = t.normalize()+pd.Timedelta(days=4-t.weekday(),hours=20)
        yield t,i,q.time.searchsorted(friday),side,original,atr,checks


def trade(q,item,mode,target,extra,end,*,friction=True):
    """Use signed liquidation prices. A tighter stop takes effect on the next M5."""
    t,i,friday,s,original,atr,checks = item
    slip = PIP*.1 if friction else 0.
    k = min(friday,end-1)
    a = slice(i,k+1)
    width = q.width[a]+extra*PIP if friction else np.zeros(k-i+1)
    entry = s*q.o[i]+slip+(width[0] if s>0 else 0.)
    risk = entry-s*original if mode in ("Original","EstruturalMovel") else 2*atr
    if risk<=0:
        return None
    if s>0:
        op,lo,hi,close = q.o[a],q.l[a],q.h[a],q.close[a]
    else:
        op,lo,hi,close = (-x[a]-width for x in (q.o,q.h,q.l,q.close))
    stop = entry-risk
    if mode in ("Movel","EstruturalMovel"):
        # The current candle cannot tighten its own stop. Lock 0.25R after 1R.
        best = np.r_[0.,np.maximum.accumulate(hi[:-1]-entry)]
        stop = np.where(best>=risk,entry+np.maximum(.25*risk,best-1.5*risk),stop)
    elif mode=="Progressivo":
        best = np.r_[0.,np.maximum.accumulate(hi[:-1]-entry)]
        stop = np.where(best>=2*risk,entry+risk,np.where(best>=risk,entry,stop))
    goal = entry+target*risk
    lost,won = lo<=stop,hi>=goal
    hit = lost|won
    j = int(hit.argmax()) if hit.any() else k-i
    level = stop[j] if mode in ("Movel","Progressivo","EstruturalMovel") else stop
    if op[j]<=level:
        reason,price = "stop",op[j]
    elif op[j]>=goal:
        reason,price = "alvo",goal
    elif i+j==friday:
        reason,price = "sexta",op[j]
    elif lost[j]:
        reason,price = "stop",level
    elif won[j]:
        reason,price = "alvo",goal
    else:
        reason,price = "fim",close[j]
    swap = q.c["compra" if s>0 else "venda"]*.00001
    carry = (q.nights[i:i+j+1]-q.nights[i])*swap if friction else np.zeros(j+1)
    # Closed M5 liquidation marks up to, but excluding, the exit candle.
    marks = (close[:j+1]-entry-slip+carry)*5.
    marks[-1] = (price-entry-slip+carry[-1])*5.
    return (t,q.time[i+j],s*entry,(risk+slip)*5.,marks,reason,s,checks)


def simulate(paths,times,contracts,bank,risk,step,pause,writer=None,key=None,*,adaptive=False):
    balance = peak = marked = float(bank)
    dd = floating = 0.
    day = week = until = None
    count = blocked = refused = conflicts = wins = losses = 0
    pos = 0
    while pos<len(paths):
        symbol,path = paths[pos]
        t,exit_at,entry,unit_risk,marks,reason,side,_ = path
        pos += 1
        if until is not None and t<until:
            blocked += 1
            continue
        if day!=t.date():
            day,day_start = t.date(),balance
        if week!=t.isocalendar()[:2]:
            week,week_start = t.isocalendar()[:2],balance
        rate = risk/2 if adaptive and balance<=peak*.97 else risk
        room = min(balance*rate,balance-day_start*(1-DAY),balance-week_start*(1-WEEK))
        if room<=1e-9:
            blocked += 1
            continue
        c = contracts[symbol]
        minimum,inc = step or c["minimo"],step or c["passo"]
        cap = min(c["maximo"],room/unit_risk,balance*c["alavancagem"]/(5*entry))
        if cap<minimum:
            refused += 1
            continue
        units = int(minimum+math.floor((cap-minimum)/inc)*inc)
        if exit_at.date()!=day:
            day,day_start = exit_at.date(),balance
        if exit_at.isocalendar()[:2]!=week:
            week,week_start = exit_at.isocalendar()[:2],balance
        equity = balance+units*marks
        highs = np.maximum(marked,np.maximum.accumulate(equity))
        floating = max(floating,100*np.max(1-equity/highs))
        marked = highs[-1]
        pnl = units*marks[-1]
        balance = equity[-1]
        peak = max(peak,balance)
        dd = max(dd,100*(1-balance/peak))
        count += 1
        wins += int(pnl>0)
        losses = losses+1 if pnl<0 else 0
        if pause and losses>=3:
            until = exit_at+pd.Timedelta(hours=24)
            losses = 0
        if writer is not None:
            writer.writerow([key,symbol,t,exit_at,side,units,reason,*[
                f"{v:.8f}".replace(".",",") for v in (units*unit_risk,pnl,balance,equity.min())]])
        nxt = bisect_right(times,exit_at,lo=pos)
        conflicts += nxt-pos
        pos = nxt
        if balance<=0:
            break
    return dict(saldo=balance,retorno=100*(balance/bank-1),queda=dd,queda_m5=floating,
                operacoes=count,ganhos=wins,recusas=refused,bloqueios=blocked,conflitos=conflicts)


def designs():
    for stop in STOPS:
        for target in TARGETS:
            yield stop,target,["Todos"]+(list(FILTERS)+["Pausa"] if stop=="ATR" and target==3 else [])


def windows(years):
    yield "Completo",END-pd.DateOffset(years=years),END
    for y in range(END.year-years,END.year):
        yield f"{y}-{y+1}",pd.Timestamp(y,12,1),pd.Timestamp(y+1,12,1)


def generate(quotes,items,contracts,years,writer):
    key = 0
    periods = list(windows(years))
    for mode,target,filters in designs():
        print(f"{mode} · {target}R",flush=True)
        for extra in SPREADS:
            by_period = {name:[] for name,_,_ in periods}
            for symbol,q in quotes.items():
                ends = {right.year:q.time.searchsorted(right) for _,_,right in periods}
                for item in items[symbol]:
                    p = trade(q,item,mode,target,extra,len(q.time))
                    if not p:
                        continue
                    by_period["Completo"].append((symbol,p))
                    year = p[0].year+int(p[0].month==12)
                    right = pd.Timestamp(year,12,1)
                    annual = p if p[1]<right else trade(q,item,mode,target,extra,ends[year])
                    by_period[f"{year-1}-{year}"].append((symbol,annual))
            for period,allpaths in by_period.items():
                allpaths.sort(key=lambda x:(x[1][0],x[0]))
                for group,pairs in GROUPS.items():
                    subset = [p for p in allpaths if p[0] in pairs]
                    for filt in filters:
                        paths = subset if filt in ("Todos","Pausa") else [p for p in subset if filt in p[1][-1]]
                        times = [p[1][0] for p in paths]
                        for bank in (100,200):
                            for risk in (.005,.01):
                                for step in (0,10,100):
                                    key += 1
                                    # Compact ledger: primary budget and actual contracts.
                                    detail = period=="Completo" and (step==0 or (bank==200 and step==100 and risk==.01))
                                    stats = simulate(paths,times,contracts,bank,risk,step,filt=="Pausa",
                                                     writer if detail else None,key)
                                    yield dict(id=key,periodo=period,grupo=group,banca=bank,risco=risk*100,
                                               minimo=str(step or "MT5"),stop=mode,alvo=target,filtro=filt,
                                               extra=extra,diario=detail,**stats)


def walk(df,years):
    """Freeze the choice before the next December. Inactive years remain visible."""
    columns = ["grupo","banca","risco","minimo"]
    rules = ["stop","alvo","filtro"]
    annual = df[df.periodo!="Completo"]
    robust = annual.groupby(columns+rules+["periodo"],as_index=False).agg(
        pior=("retorno","min"),n=("operacoes","min"),queda=("queda_m5","max"))
    labels = [p for p,_,_ in list(windows(years))[1:]]
    rows = []
    for j in range(2,len(labels)):
        training = robust[robust.periodo.isin(labels[:j])]
        score = training.groupby(columns+rules,as_index=False).agg(
            anos=("pior","size"),pior=("pior","min"),n=("n","min"),queda=("queda","max"))
        ok = score[(score.anos==j)&(score.pior>0)&(score.n>=20)]
        chosen = ok.sort_values(["pior","queda"]+rules,ascending=[False,True,True,True,True]).drop_duplicates(columns)
        future = annual[annual.periodo==labels[j]]
        base = future[columns+["extra"]].drop_duplicates()
        tests = base.merge(chosen[columns+rules],on=columns,how="left").merge(
            future[columns+rules+["extra","retorno","queda_m5","operacoes"]],how="left",
            on=columns+rules+["extra"],validate="one_to_one")
        tests["teste"] = labels[j]
        tests["treino_ate"] = labels[j-1]
        tests["selecionada"] = tests.stop.notna()
        rows.append(tests)
    return pd.concat(rows,ignore_index=True)


def run(root,spec,out,years):
    contracts = specs(spec)
    start = END-pd.DateOffset(years=years)
    quotes,items,coverage = {},{},[]
    for pair in USD_PAIRS:
        print("Preparando",pair,flush=True)
        frame = load_m5(root/pair/f"{pair}_M5_{years}anos.txt",pair,completed_year=True)
        frame = frame[(frame.index>=start)&(frame.index<END)]
        counts = frame.resample("MS").size()
        gaps = frame.index.to_series().diff()
        if (len(counts)!=years*12 or counts.min()<4500 or gaps.max()>pd.Timedelta(days=5)
                or frame.index[0]-start>pd.Timedelta(days=5) or END-frame.index[-1]>pd.Timedelta(days=5)):
            raise ValueError(f"Histórico insuficiente em {pair}")
        quotes[pair] = Quotes(frame,contracts[pair])
        items[pair] = list(prepare(quotes[pair],signals(frame)))
        if not items[pair]:
            raise ValueError(f"Sem sinais em {pair}")
        coverage.append(dict(par=pair,inicio=frame.index[0],fim=frame.index[-1],velas=len(frame),
                             intervalos=int(sum(gaps>pd.Timedelta(minutes=5))),sinais=len(items[pair])))
    out.mkdir(exist_ok=True,parents=True)
    with (out/"diario.csv").open("w",encoding="utf-8-sig",newline="") as f:
        writer = csv.writer(f,delimiter=";")
        writer.writerow("id par entrada saida direcao unidades motivo risco_rs resultado saldo minimo_m5".split())
        df = pd.DataFrame(generate(quotes,items,contracts,years,writer))
    tests = walk(df,years)
    for name,table in (("comparativo",df),("progressivo",tests),("cobertura",pd.DataFrame(coverage))):
        table.to_csv(out/f"{name}.csv",index=False,encoding="utf-8-sig",sep=";",decimal=",")
    template = Path(__file__).with_suffix(".html").read_text()
    report = template.replace("__DATA__",df.to_json(orient="records")).replace("__TEST__",tests.to_json(orient="records"))
    (out/"pacifico.html").write_text(report)


if __name__=="__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("root",type=Path)
    parser.add_argument("spec",type=Path)
    parser.add_argument("out",type=Path)
    parser.add_argument("years",type=int,choices=(3,4,5))
    args = parser.parse_args()
    run(args.root,args.spec,args.out,args.years)
