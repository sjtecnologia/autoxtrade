"""Elite research. Only files from the existing demo monitor are read."""
import argparse
import json
import time
from pathlib import Path
from urllib.request import urlopen
from itertools import product

import numpy as np
import pandas as pd

from paper.expansion import (START, END, PERIODS, SPREADS, specs, Quotes, load_m5,
                             prepare, signals, trend, bars, split, simulate)
from paper.variants import Schedule
from paper.collect_eurusd import DWX
from paper.demo_monitor import save, ARCHIVE
from paper.live_quotes import quotes

PAIRS=("GBPUSD.sd","NZDUSD.sd")
GROUPS=("GBP H4","NZD livre","NZD H4","Dupla","Dupla H4")
LOGIN="1316651"
URL=("https://api.bcb.gov.br/dados/serie/bcdata.sgs.4390/dados?"
     "formato=json&dataInicial=01/12/2021&dataFinal=30/11/2026")


def benchmark(records,left,right):
    expected=pd.period_range(left,right-pd.Timedelta(days=1),freq="M")
    dates=pd.to_datetime([x["data"] for x in records],format="%d/%m/%Y").to_period("M")
    rates=pd.Series([float(x["valor"]) for x in records],index=dates)
    if dates.has_duplicates or not np.isfinite(rates.reindex(expected)).all():
        return None
    return float(100*((1+rates.loc[expected]/100).prod()-1))


def bootstrap(returns,n=2000):
    """Circular moving blocks preserve short sequences of adjacent trades."""
    r=np.asarray(returns,float)
    if len(r)<30:
        return {}
    rng=np.random.default_rng(1316651)
    idx=rng.integers(0,len(r),(n,(len(r)+4)//5))
    samples=r[(idx[:,:,None]+np.arange(5)).reshape(n,-1)[:,:len(r)]%len(r)]
    equity=np.cumprod(np.maximum(0,1+samples),axis=1)
    dd=100*(1-equity/np.maximum(1,np.maximum.accumulate(equity,axis=1))).max(axis=1)
    final=100*(equity[:,-1]-1)
    run=np.zeros(n,int)
    longest=run.copy()
    for col in samples.T:
        run=(run+1)*(col<0)
        longest=np.maximum(longest,run)
    return dict(retorno_p05=np.percentile(final,5),queda_p95=np.percentile(dd,95),
                perdas_seguidas_p95=int(np.quantile(longest,.95,method="higher")),
                negativos_pct=100*np.mean(final<0))


class Journal:
    def __init__(self,bank):
        self.balance=bank
        self.rows=[]

    def writerow(self,row):
        _,pair,t,end,side,units,reason,*values=row
        risk,pnl,balance,_=[float(v.replace(",",".")) for v in values]
        self.rows.append(dict(par=pair,entrada=t,saida=end,lado=side,unidades=units,
                              motivo=reason,risco=risk,pnl=pnl,ret=pnl/self.balance,saldo=balance))
        self.balance=balance


def monthly(rows,left,right):
    months=pd.period_range(left,right-pd.Timedelta(days=1),freq="M")
    result=pd.Series(1.,index=months)
    for x in rows:
        result.loc[x["saida"].to_period("M")]*=1+x["ret"]
    return result-1


def book(frame,q,zone,start,schedule=None):
    seq=[v for tag,v in signals(frame,60,zone) if tag=="DiDi" and v[0]>=start]
    times=pd.DatetimeIndex([v[0] for v in seq])
    direction=trend(frame,240,times)
    # Median of the 48 previous complete H1 ranges, excluding the signal bar.
    h=bars(frame,60).set_index("timestamp")
    ranges=h.high-h.low
    ratio=ranges/ranges.shift().rolling(48).median().replace(0,np.nan)
    items=[]
    for (t,s,stop,atr,_),a in zip(seq,direction):
        state=schedule.status(t) if schedule else "missing"
        items.append((t,s,stop,atr,(a==s,float(ratio.at[t]),state)))
    return list(prepare(q,items))


def eligible(p,h4,limit,news):
    aligned,vol,status=p[-1]
    return ((not h4 or aligned) and (not limit or vol<=limit) and
            (news=="Sem agenda" or status=="clear" or (news=="Controle" and status=="blocked")))


def evaluate(markets,books,contracts,periods,rates,live=False):
    results,correlations,logs=[],[],[]
    choices=[(4,1.5,True)] if live else list(product((3,4,5),(0,1.25,1.5,1.75),(False,True)))
    extras=(0.,) if live else SPREADS
    for target,extra in product(sorted({x[0] for x in choices}),extras):
        print("Alvo",target,"spread adicional",extra,flush=True)
        pool={s:split(markets[s],books[s],target,extra,"Fixa" if s==PAIRS[0] else "Móvel",periods)
              for s in PAIRS}
        for period,left,right in periods:
            selic=benchmark(rates,left,right) if rates and not live else None
            for _,limit,adaptive in [x for x in choices if x[0]==target]:
                news_modes=["Controle","Notícias"] if live else ["Sem agenda"]
                if not live and target==4 and limit==1.5 and adaptive:
                    news_modes+=["Controle","Notícias"]
                for news in news_modes:
                    gb,nz=PAIRS
                    a=[(gb,p) for p in pool[gb][period] if eligible(p,True,limit,news)]
                    b=[(nz,p) for p in pool[nz][period] if eligible(p,False,limit,news)]
                    c=[x for x in b if x[1][-1][0]]
                    groups=[a,b,c,a+b,a+c]
                    series={}
                    for group,seq in zip(GROUPS,groups):
                        seq.sort(key=lambda x:(x[1][0],x[0]))
                        times=[x[1][0] for x in seq]
                        for bank,step in product((100,200),(0,10)):
                            j=Journal(bank)
                            stats=simulate(seq,times,contracts,bank,.005,step,True,j,adaptive=adaptive)
                            params=dict(grupo=group,banca=bank,minimo=step or "MT5",
                                alvo=target,vol=limit,adaptativo=adaptive,agenda=news,
                                periodo=period,extra=extra)
                            core=target==4 and limit==1.5 and adaptive
                            open_trade=None
                            if live and j.rows and j.rows[-1]["motivo"]=="fim":
                                open_trade=j.rows.pop()
                            if core and not extra:
                                logs.extend({**params,**x} for x in j.rows)
                            if core and period=="Completo" and not extra and news=="Sem agenda":
                                stats.update(bootstrap([x["ret"] for x in j.rows]))
                            if not live and group in GROUPS[:3] and news=="Sem agenda" and core:
                                series[group,bank,step]=monthly(j.rows,left,right)
                            results.append({**params,**stats,"selic":selic,"sinais":len(seq),
                                "encerradas":len(j.rows),"realizado":j.rows[-1]["saldo"] if j.rows else bank,
                                "aberta":(open_trade["par"]+(" compra" if open_trade["lado"]>0 else " venda")
                                          if open_trade else "")})
                    if series and news=="Sem agenda":
                        for bank,step in product((100,200),(0,10)):
                            for second in GROUPS[1:3]:
                                x,y=series[GROUPS[0],bank,step],series[second,bank,step]
                                ok=len(x)>=12 and x.std()>0 and y.std()>0
                                correlations.append(dict(periodo=period,banca=bank,minimo=step or "MT5",
                                   extra=extra,par=second,meses=len(x),ativos=int(((x!=0)&(y!=0)).sum()),
                                   correlacao=x.corr(y) if ok else None))
    return pd.DataFrame(results),pd.DataFrame(correlations),pd.DataFrame(logs)


def compute(frames,contracts,zone,periods,agenda,rates,live=False):
    markets,books,coverage={},{},[]
    for pair,f in frames.items():
        q=markets[pair]=Quotes(f,contracts[pair])
        schedule=Schedule(agenda,pair)
        items=books[pair]=book(f,q,zone,periods[0][1],schedule)
        coverage.append(dict(par=pair,velas=len(f),sinais=len(items),
                 com_agenda=sum(i[-1][2]!="missing" for i in items),
                 bloqueados=sum(i[-1][2]=="blocked" for i in items),
                 ultima=str(f.index[-1]),agenda=schedule.status(f.index[-1])))
    return (*evaluate(markets,books,contracts,periods,rates,live),pd.DataFrame(coverage))


def selection(df,corr):
    # Freeze selection from development only, including the minimum coverage rule.
    selected=[]
    for (bank,step),g in corr.groupby(["banca","minimo"],sort=False):
        train=g[(g.periodo=="Desenvolvimento")&(g.extra==0)&(g.ativos>=12)&g.correlacao.notna()]
        if len(train)!=2:
            selected.append(dict(banca=bank,minimo=step,escolha="Cobertura insuficiente"))
            continue
        best=train.loc[train.correlacao.abs().idxmin()]
        choice="Dupla H4" if best.par=="NZD H4" else "Dupla"
        tests=df[(df.grupo==choice)&(df.banca==bank)&(df.minimo==step)&
                 (df.periodo=="Validação")&(df.vol==1.5)&(df.alvo==4)&df.adaptativo&
                 (df.agenda=="Sem agenda")]
        for row in tests.itertuples():
            selected.append(dict(banca=bank,minimo=step,escolha=choice,
                    correlacao_desenvolvimento=best.correlacao,extra=row.extra,
                    operacoes=row.operacoes,retorno_validacao=row.retorno if row.operacoes else None,
                    queda_validacao=row.queda_m5 if row.operacoes else None))
    return pd.DataFrame(selected)


def stability(df):
    keys=["grupo","banca","minimo","periodo","adaptativo"]
    values=df[df.agenda=="Sem agenda"]
    grid=values.groupby(keys+["alvo","vol"]).agg(pior=("retorno","min"),
           queda=("queda_m5","max"),amostra=("operacoes","min")).reset_index()
    grid["positivo"]=(grid.pior>0)&(grid.amostra>=50)&(grid.queda<=10)
    return grid.groupby(keys).agg(variantes=("pior","size"),passaram=("positivo","sum"),
               menor_retorno=("pior","min"),maior_queda=("queda","max")).reset_index()


def report(out,frames,c,zone,periods,agenda,rates,live=False):
    df,corr,log,coverage=compute(frames,c,zone,periods,agenda,rates,live)
    if not live:
        for name,summary in [("escolha",selection(df,corr)),("estabilidade",stability(df))]:
            save(out/(name+".csv"),summary.to_csv(index=False,sep=";",decimal=",",float_format="%.8f").encode("utf-8-sig"))
    for file,table in [("resultados",df),("correlacao",corr),("diario",log),("cobertura",coverage)]:
        if len(table.columns):
            save(out/(file+".csv"),table.to_csv(index=False,sep=";",decimal=",",float_format="%.8f").encode("utf-8-sig"))
    page=Path(__file__).with_suffix(".html").read_text()
    for key,table in [("DATA",df),("CORR",corr),("COVER",coverage)]:
        page=page.replace("__"+key+"__",table.to_json(orient="records"))
    page=page.replace("__LIVE__",str(live).lower())
    if not live:
        page=page.replace("__PRICES__","{}")
    save(out/"elite.html",page.encode())


def history(root,out,c,zone):
    frames={}
    for pair in PAIRS:
        f=load_m5(root/pair/f"{pair}_M5_5anos.txt",pair,completed_year=True)
        f=f[(f.index>=START)&(f.index<END)]
        counts=f.resample("MS").size()
        if len(counts)!=60 or counts.min()<4500 or f.index.to_series().diff().max()>pd.Timedelta(days=5):
            raise ValueError("Histórico incompleto em "+pair)
        frames[pair]=f
    rates=[]
    try:
        with urlopen(URL,timeout=15) as response:
            raw=response.read()
        source=json.loads(raw)
        if benchmark(source,START,END) is None:
            raise ValueError("Série incompleta")
        save(out/"selic.json",raw)
        rates=source
    except (OSError,KeyError,ValueError,TypeError) as e:
        print("Selic indisponível",e)
    report(out,frames,c,zone,PERIODS,DWX/f"AutoxAgenda_{LOGIN}.txt",rates)


def snapshot(root,zone):
    frames={}
    for pair in PAIRS:
        source=root/(pair+".json")
        if not 0<=time.time()-source.stat().st_mtime<480:
            raise ValueError("Arquivo M5 atrasado em "+pair)
        payload=json.loads(source.read_bytes())[pair+"_M5"]
        current=pd.to_datetime(max(payload),format="%Y.%m.%d %H:%M")
        now=pd.Timestamp.now(tz=zone).tz_localize(None)
        if not pd.Timedelta(0)<=now-current<pd.Timedelta(minutes=8):
            raise ValueError("Confira horário e fuso do MT5")
        price=float(payload[max(payload)]["open"])
        f=load_m5(source,pair)
        if not 0<price<100 or f.index[-1]>=current:
            raise ValueError("Aguardando abertura estável")
        f.loc[current,["open","high","low","close","volume"]]=[price]*4+[0.]
        if len(f)<2000 or f.index.to_series().diff().max()>pd.Timedelta(days=5):
            raise ValueError("Histórico insuficiente em "+pair)
        frames[pair]=f
    if len({f.index[-1] for f in frames.values()})!=1:
        raise ValueError("Sincronizando os dois pares")
    return frames,current


def monitor(root,c,zone):
    import fcntl
    import webbrowser
    from http.server import BaseHTTPRequestHandler,ThreadingHTTPServer
    from threading import Thread
    out=root/"EliteDemo"/LOGIN
    out.mkdir(parents=True,exist_ok=True)
    lock=(out/"monitor.lock").open("a")
    fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
    state={"page":b""}
    class Handler(BaseHTTPRequestHandler):
        def log_message(self,*args):
            pass
        def do_GET(self):
            if self.headers.get("Host") not in ("127.0.0.1:8767","localhost:8767") or self.path!="/":
                self.send_error(404)
                return
            self.send_response(200)
            self.send_header("Content-Type","text/html;charset=utf-8")
            self.send_header("Cache-Control","no-store")
            self.end_headers()
            self.wfile.write(state["page"])
    def waiting(msg):
        from html import escape
        state["page"]=('<meta charset="utf-8"><meta http-equiv="refresh" content="15"><h2>Elite · Simulação em pausa</h2>'
                       '<p>'+escape(msg)+'</p><p>Mantenha o MT5 na demo e o monitor 8766 ligados. Nova consulta em 15 segundos.</p>').encode()
    waiting("Conferindo arquivos")
    server=ThreadingHTTPServer(("127.0.0.1",8767),Handler)
    Thread(target=server.serve_forever,daemon=True).start()
    webbrowser.open("http://127.0.0.1:8767/")
    last=None
    begin_file=out/"inicio.txt"
    while True:
        try:
            prices=quotes(DWX,LOGIN,PAIRS)
            if len(prices)!=2:
                raise ValueError("Confira a demo 1316651 e as duas cotações DWX")
            frames,t=snapshot(ARCHIVE/LOGIN,zone)
            if last is not None and t<last:
                raise ValueError("Relógio do histórico retrocedeu")
            if last!=t:
                if not begin_file.exists():
                    save(begin_file,str(t+pd.Timedelta(minutes=5)).encode())
                begin=pd.Timestamp(begin_file.read_text())
                if any(f.index[0]>begin for f in frames.values()):
                    raise ValueError("O histórico salvo perdeu o início do acompanhamento")
                report(out,frames,c,zone,(("Demo",begin,t+pd.Timedelta(minutes=5)),),
                       DWX/f"AutoxAgenda_{LOGIN}.txt",[],True)
                last=t
            page=(out/"elite.html").read_text()
            state["page"]=page.replace("__PRICES__",json.dumps(prices)).encode()
        except (ValueError,KeyError,TypeError,IndexError,OSError,RuntimeError) as exc:
            waiting(str(exc))
        time.sleep(10)


if __name__=="__main__":
    p=argparse.ArgumentParser()
    p.add_argument("root",type=Path)
    p.add_argument("out",type=Path)
    p.add_argument("--zone",default="Europe/Athens")
    p.add_argument("--live",action="store_true")
    args=p.parse_args()
    c=specs(args.out/"contratos.csv")
    if args.live:
        monitor(args.root,c,args.zone)
    else:
        history(args.root,args.out,c,args.zone)
