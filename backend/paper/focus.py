"""Archived M5 research only. Fixed hypotheses, no order interface."""
import argparse
from pathlib import Path

import numpy as np
import pandas as pd

from paper.multi import START, END, ACCOUNTS, USD_PAIRS, proposals, specs
from paper.pacific import Quotes, prepare, trade, simulate, SPREADS, PIP
from paper.eurusd_lab import load_m5
from trading.didi_strategy import _build_indicator_frame

GBP = "GBPUSD.sd"
CUT = pd.Timestamp("2024-12-01")
PERIODS = (("Completo",START,END),("Desenvolvimento",START,CUT),("Validação",CUT,END))
FRAMES = {"M30":30,"H1":60,"H4":240,"D1":1440}
LIMIT = 2.5


def bars(frame, minutes):
    # Server-day bins. Allow short session breaks on H4 and D1 only.
    group = frame.resample(f"{minutes}min")
    agg = group.agg(dict(open="first",high="max",low="min",close="last",volume="sum"))
    count = minutes//5
    threshold = count if minutes<=60 else int(np.ceil(.95*count))
    agg = agg[group.size()>=threshold].copy()
    agg.index += pd.Timedelta(minutes=minutes)
    return agg.rename_axis("timestamp").reset_index()


def signals(frame, minutes, zone):
    m = _build_indicator_frame(bars(frame,minutes))
    if m is None or len(m)<50:
        raise ValueError("Histórico insuficiente ou indicadores indisponíveis")
    m.index = pd.DatetimeIndex(m.timestamp)
    lows, highs = m.low.rolling(5).min(), m.high.rolling(5).max()
    for t,s,_,atr,meta in proposals(m,zone):
        name = meta[0]
        if name!="DiDi" and not (minutes==30 and name=="Londres"):
            continue
        i = frame.index.searchsorted(t)
        if i>=len(frame) or frame.index[i]-t>pd.Timedelta(minutes=15 if minutes>=240 else 0):
            continue
        barrier = (lows.at[t] if s==1 else highs.at[t])-s*.25*atr
        yield name,(frame.index[i],s,barrier,atr,meta)


def profiles(name):
    target = 4 if name=="DiDi" else 2
    choices = [("Referência","ATR",3,None)]
    for label,mode in (("Alvo","ATR"),("Estrutural","Original"),
                       ("Proteção","Progressivo"),("Móvel","Movel")):
        choices.append((label,mode,target,None))
        choices.append((label+" + filtro",mode,target,LIMIT))
    return choices


def paths_for(markets, prepared, profile, extra):
    _,mode,target,limit = profile
    paths = {name:[] for name,_,_ in PERIODS}
    filtered = {name:0 for name in paths}
    for pair,items in prepared.items():
        q = markets[pair]
        boundary = q.time.searchsorted(CUT)
        for item in items:
            t,i = item[:2]
            period = "Desenvolvimento" if t<CUT else "Validação"
            if limit is not None and q.width[i]/PIP+extra>limit+1e-9:
                for key in ("Completo",period):
                    filtered[key]+=1
                continue
            path = trade(q,item,mode,target,extra,len(q.time))
            if path is None:
                for key in ("Completo",period):
                    filtered[key]+=1
                continue
            paths["Completo"].append((pair,path))
            if t<CUT<=path[1]:
                path = trade(q,item,mode,target,extra,boundary)
            paths[period].append((pair,path))
    for seq in paths.values():
        seq.sort(key=lambda p:(p[1][0],p[0]))
    return paths,filtered


def evaluate(markets,books,contracts):
    rows = []
    for (name,tf),prepared in books.items():
        print(name,tf,flush=True)
        for profile in profiles(name):
            for extra in SPREADS:
                paths,filtered = paths_for(markets,prepared,profile,extra)
                for period,seq in paths.items():
                    times = [p[0] for _,p in seq]
                    for bank,risk,step in ACCOUNTS:
                        stats = simulate(seq,times,contracts,bank,risk,step,True)
                        rows.append(dict(estrategia=name,tempo=tf,perfil=profile[0],
                            alvo=profile[2],limite_pips=profile[3],extra=extra,
                            periodo=period,banca=bank,risco=risk*100,minimo=str(step or "MT5"),
                            filtrados=filtered[period],**stats))
    return pd.DataFrame(rows)


def compare(rows):
    keys = ["estrategia","tempo","perfil","alvo","banca","risco","minimo"]
    fields = ["operacoes","retorno","queda_m5","saldo","recusas","filtrados"]
    joined = []
    for period,_,_ in PERIODS:
        for extra in SPREADS:
            part = rows[(rows.periodo==period)&(rows.extra==extra)].set_index(keys,verify_integrity=True)
            joined.append(part[fields].add_prefix(period+("_stress_" if extra else "_")))
    table = pd.concat(joined,axis=1).reset_index()
    if table.isna().any().any():
        raise ValueError("Comparação incompleta")
    table["consistente"] = True
    for label in ("Desenvolvimento","Validação"):
        for suffix in ("_","_stress_"):
            col = label+suffix
            table["consistente"] &= ((table[col+"operacoes"]>=50)&
                (table[col+"retorno"]>0)&(table[col+"queda_m5"]<=10))
    return table


def run(root,out,zone):
    contracts = specs(out/"contratos.csv")
    markets,books,coverage = {},{},[]
    for pair in USD_PAIRS:
        print("Histórico",pair,flush=True)
        f = load_m5(root/pair/f"{pair}_M5_5anos.txt",pair,completed_year=True)
        f = f[(f.index>=START)&(f.index<END)]
        counts = f.resample("MS").size()
        if len(counts)!=60 or counts.min()<4500 or f.index.to_series().diff().max()>pd.Timedelta(days=5):
            raise ValueError("Histórico incompleto em "+pair)
        q = markets[pair] = Quotes(f,contracts[pair])
        for tf,minutes in FRAMES.items():
            if pair!=GBP and tf!="M30":
                continue
            candidates = list(signals(f,minutes,zone))
            names = (["DiDi"] if pair==GBP else [])+(["Londres"] if tf=="M30" else [])
            for name in names:
                items = list(prepare(q,(item for tag,item in candidates if tag==name)))
                books.setdefault((name,tf),{})[pair] = items
                coverage.append(dict(par=pair,tempo=tf,estrategia=name,velas=len(f),
                                     inicio=f.index[0],fim=f.index[-1],sinais=len(items),fuso=zone))
    results = evaluate(markets,books,contracts)
    summary = compare(results)
    for file,table in [("cenarios",results),("comparacao",summary),("cobertura",pd.DataFrame(coverage))]:
        table.to_csv(out/(file+".csv"),index=False,sep=";",decimal=",",encoding="utf-8-sig",float_format="%.8f")
    template = Path(__file__).with_suffix(".html").read_text()
    (out/"foco.html").write_text(template.replace("__DATA__",summary.to_json(orient="records")))
    print("Cenários na triagem:",int(summary.consistente.sum()),"de",len(summary))


if __name__=="__main__":
    parser=argparse.ArgumentParser()
    parser.add_argument("root",type=Path)
    parser.add_argument("out",type=Path)
    parser.add_argument("--zone",default="Europe/Athens")
    args=parser.parse_args()
    run(args.root,args.out,args.zone)
