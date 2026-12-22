"""Paper only. Fixed H1 structural entries and London M30 with one shared position."""
import argparse
import hashlib
import json
from pathlib import Path
from itertools import product

import numpy as np
import pandas as pd

from paper.focus import (START, END, PERIODS, LIMIT, USD_PAIRS, SPREADS, PIP, bars,
                         signals, specs, Quotes, load_m5, prepare, trade, simulate)

FUTURE = pd.Timestamp("2027-01-01")
TRENDS = ("Livre","H4","D1","H4+D1")
EXITS = ("Fixa","Móvel","Parcial")
ACCOUNTS = ("MT5","Unidade","Cent")
GROUPS = (*USD_PAIRS,"DiDi 4","Combinada")


def trend(frame, minutes, times):
    b = bars(frame,minutes).set_index("timestamp")
    mean = b.close.rolling(20).mean()
    slope = mean.diff(3)
    side = (b.close.gt(mean)&slope.gt(0)).astype(int)-(b.close.lt(mean)&slope.lt(0)).astype(int)
    return side.reindex(times,method="ffill",tolerance=pd.Timedelta(minutes=minutes)).fillna(0).to_numpy()


def candidates(f,q,zone,start):
    h = [v for k,v in signals(f,60,zone) if k=="DiDi" and v[0]>=start]
    ts = pd.DatetimeIndex([x[0] for x in h])
    t4,td = (trend(f,m,ts) for m in (240,1440))
    didi=[]
    for item,a,b in zip(h,t4,td):
        t,s,stop,atr,_ = item
        flags = {"Livre"}
        if a==s:
            flags.add("H4")
        if b==s:
            flags.add("D1")
        if a==b==s:
            flags.add("H4+D1")
        didi.append((t,s,stop,atr,flags))
    london = [v for k,v in signals(f,30,zone) if k=="Londres" and v[0]>=start]
    return list(prepare(q,didi)),list(prepare(q,london))


def path(q,item,target,extra,end,exit_type):
    if item[1]>=end or q.width[item[1]]/PIP+extra>LIMIT+1e-9:
        return None
    mode = "Original" if exit_type=="Fixa" else "EstruturalMovel"
    runner = trade(q,item,mode,target,extra,end)
    if runner is None or exit_type!="Parcial":
        return runner
    half = trade(q,item,"Original",1,extra,end)
    if half[5]!="alvo":
        return runner
    # Each half is a legal volume. The realized half stops accruing swaps.
    marks = runner[4]
    first = np.pad(half[4],(0,len(marks)-len(half[4])),mode="edge")
    return (*runner[:4],(first+marks)/2,"parcial+"+runner[5],*runner[6:])


def split(q,items,target,extra,exit_type,periods):
    result = {k:[] for k,_,_ in periods}
    for item in items:
        p = path(q,item,target,extra,len(q.time),exit_type)
        if p is None:
            continue
        for name,left,right in periods:
            if left<=p[0]<right:
                part = p if p[1]<right else path(q,item,target,extra,q.time.searchsorted(right),exit_type)
                result[name].append(part)
    return result


def capital(seq,c,risk,step):
    # Before portfolio conflicts and pauses. No allowance for unexpected gaps.
    req = [max(p[3]/risk,5*p[2]/c[s]["alavancagem"])*(step or c[s]["minimo"]) for s,p in seq]
    if not req:
        return (None,)*3
    return tuple(np.ceil(np.quantile(req,[0,.5,.9],method="higher")*100)/100)


def account(contracts,kind,partial):
    step = {"MT5":0,"Unidade":1,"Cent":10}[kind]
    if not partial:
        return contracts,step
    adjusted={}
    for pair,c in contracts.items():
        if not step and c["minimo"]!=c["passo"]:
            raise ValueError("Confira incremento para saídas parciais")
        adjusted[pair]=dict(c,minimo=2*c["minimo"],passo=2*c["passo"])
    return adjusted,2*step


def score(rows,seq,contracts,kinds,params,partial=False):
    seq.sort(key=lambda x:(x[1][0],x[0]))
    times = [p[0] for _,p in seq]
    for kind in kinds:
        c,step=account(contracts,kind,partial)
        for risk in (.005,.01):
            low,median,p90=capital(seq,c,risk,step)
            for bank in (100,200):
                stats=simulate(seq,times,c,bank,risk,step,True)
                rows.append(dict(**params,conta=kind,banca=bank,risco=risk*100,sinais=len(seq),
                                 piso=low,mediana=median,p90=p90,**stats))


def evaluate(markets,books,contracts,periods,kinds):
    rows=[]
    for extra in SPREADS:
        london={s:split(q,books[s][1],2,extra,"Fixa",periods) for s,q in markets.items()}
        for period,_,_ in periods:
            seq=[(s,p) for s in markets for p in london[s][period]]
            score(rows,seq,contracts,kinds,dict(grupo="Londres",alvo=2,saida="Fixa",
                  tendencia="Livre",periodo=period,extra=extra))
        for target,exit_type in product((3,4,5,6),EXITS):
            print(kinds,extra,target,exit_type,flush=True)
            paths={s:split(q,books[s][0],target,extra,exit_type,periods) for s,q in markets.items()}
            for period,_,_ in periods:
                for filt in TRENDS:
                    base={s:[(s,p) for p in paths[s][period] if filt in p[-1]] for s in markets}
                    pooled=sum(base.values(),[])
                    for group in GROUPS:
                        # Equal halves apply to every position in a partial portfolio.
                        seq=base[group] if group in base else pooled.copy()
                        if group=="Combinada":
                            if exit_type=="Parcial":
                                continue
                            seq.extend((s,p) for s in markets for p in london[s][period])
                        score(rows,seq,contracts,kinds,dict(grupo=group,alvo=target,saida=exit_type,
                              tendencia=filt,periodo=period,extra=extra),exit_type=="Parcial")
    return pd.DataFrame(rows)


def summarize(df):
    keys=["grupo","alvo","saida","tendencia","conta","banca","risco"]
    cols=["saldo","operacoes","retorno","queda_m5","recusas","mediana","piso","p90"]
    parts=[]
    for (period,extra),g in df.groupby(["periodo","extra"]):
        prefix=period+("_stress_" if extra else "_")
        parts.append(g.set_index(keys,verify_integrity=True)[cols].add_prefix(prefix))
    table=pd.concat(parts,axis=1).reset_index()
    screen=df[df.periodo!="Completo"].groupby(keys).agg(amostra=("operacoes","min"),
            pior_retorno=("retorno","min"),pior_queda=("queda_m5","max"),n=("retorno","size")).reset_index()
    if not screen.n.eq(len(parts)-(2 if "Completo" in set(df.periodo) else 0)).all():
        raise ValueError("Janelas incompletas")
    screen["triagem"]=(screen.amostra>=50)&(screen.pior_retorno>0)&(screen.pior_queda<=10)
    return table.merge(screen,on=keys,validate="1:1")


def run(root,out,zone,login=None):
    periods=PERIODS
    start,end=START,END
    if login:
        end=pd.Timestamp.now(tz="UTC").tz_localize(None).normalize().replace(day=1)
        if end<=FUTURE:
            raise ValueError("Primeira janela futura completa disponível em fevereiro de 2027")
        start=FUTURE
        periods=(("Futuro",start,end),)
    contracts=specs(out/"contratos.csv")
    markets,books,coverage={},{},[]
    for pair in USD_PAIRS:
        print(pair,flush=True)
        file=root/pair/f"{pair}_M5_5anos.txt"
        f=load_m5(file,pair,completed_year=True)
        f=f[(f.index>=START)&(f.index<END)]
        if login:
            f=pd.concat([f,collect(out,login,pair,end)])
        counts=f.resample("MS").size()
        if (len(counts)!=(end.year-START.year)*12+end.month-START.month or counts.min()<4500 or
                f.index.to_series().diff().max()>pd.Timedelta(days=5) or f.index.has_duplicates or
                f.index[0]>START+pd.Timedelta(days=5) or f.index[-1]<end-pd.Timedelta(days=5)):
            raise ValueError("Confira histórico "+pair)
        q=markets[pair]=Quotes(f,contracts[pair])
        d,l=books[pair]=candidates(f,q,zone,start)
        coverage.append(dict(par=pair,inicio=start,fim_exclusivo=end,fuso=zone,velas=len(f),
                  didi=len(d),londres=len(l),sha256=hashlib.sha256(f.to_csv().encode()).hexdigest()))
    data=evaluate(markets,books,contracts,periods,("MT5","Unidade"))
    for q in markets.values():
        q.width=np.maximum(q.width,1.4*PIP)
    cent=evaluate(markets,books,contracts,periods,("Cent",))
    df=pd.concat([data,cent],ignore_index=True)
    table=summarize(df)
    for name,frame in [("cenarios",df),("resumo",table),("cobertura",pd.DataFrame(coverage))]:
        frame.to_csv(out/(name+".csv"),sep=";",decimal=",",index=False,float_format="%.8f",encoding="utf-8-sig")
    label="Futuro" if login else "Completo"
    page=Path(__file__).with_suffix(".html").read_text()
    (out/"expansao.html").write_text(page.replace("__PERIOD__",label).replace("__END__",str(end.date()))
        .replace("__ROWS__",table.to_json(orient="records")))
    print("Configurações",len(table),"Simulações",len(df))


def collect(out,login,pair,end):
    from paper.collect_eurusd import DWX,month
    rows={}
    for t in pd.date_range(END,end,freq="MS",inclusive="left"):
        right=t+pd.offsets.MonthBegin()
        rows.update(month(DWX,login,t.tz_localize("UTC").to_pydatetime(),
                          right.tz_localize("UTC").to_pydatetime(),pair))
    file=out/(pair+"_futuro.txt")
    file.write_text(json.dumps({pair+"_M5":rows}))
    # All requested months have closed. load_m5 otherwise drops the final candle.
    return load_m5(file,pair,closed_archive=True)


if __name__=="__main__":
    p=argparse.ArgumentParser()
    p.add_argument("root",type=Path)
    p.add_argument("out",type=Path)
    p.add_argument("--zone",default="Europe/Athens")
    p.add_argument("--future",type=int)
    args=p.parse_args()
    run(args.root,args.out,args.zone,args.future)
