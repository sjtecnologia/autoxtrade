"""Estudo offline de uma banca compartilhada, sem envio de ordens."""
import argparse
import json
import math
from pathlib import Path
import numpy as np
import pandas as pd
from paper.annual import END, Market, setups
from paper.collect_eurusd import USD_PAIRS
from paper.eurusd_lab import load_m5
from paper.small_account import Costs, indicators

RULES = [(30,"DiDi",3), (60,"DiDi",2), (240,"Retração",3)]
DAY, WEEK = .02, .04


def specs(path):
    df = pd.read_csv(path, sep=";",dtype=str).set_index("par").replace(",", ".", regex=True)
    if len(df)!=4 or set(df.index)!=set(USD_PAIRS):
        raise ValueError("Confira os quatro pares da demo")
    values = df[["minimo","passo","maximo","compra","venda","spread_pips","alavancagem"]].astype(float)
    if (not np.isfinite(values).all().all() or
        (values[["minimo","passo","spread_pips","alavancagem"]] <= 0).any().any() or
        (values.maximo < values.minimo).any() or
        (values[["minimo","passo","maximo"]] % 1 != 0).any().any()):
        raise ValueError("Especificações inválidas. Execute AutoxCustos novamente")
    return values.to_dict("index")


def candidates(root, years, contracts):
    start = END-pd.DateOffset(years=years)
    pools = {0:[], .5:[]}
    coverage = []
    for pair in USD_PAIRS:
        print("Calculando",pair,flush=True)
        c = contracts[pair]
        frame = load_m5(root/pair/f"{pair}_M5_{years}anos.txt",pair,completed_year=True)
        frame = frame[(frame.index>=start)&(frame.index<END)]
        counts = frame.resample("MS").size()
        gaps = frame.index.to_series().diff()
        if len(counts)!=years*12 or counts.min()<4500 or gaps.max()>pd.Timedelta(days=5):
            raise ValueError(f"Histórico insuficiente em {pair}")
        coverage.append(dict(par=pair,velas=len(frame),intervalos=int(sum(gaps>pd.Timedelta(minutes=5))),**c))
        markets = {}
        for extra in pools:
            costs = Costs(long_points=c["compra"],short_points=c["venda"])
            m = Market(frame,pair,costs,split=END)
            m.ask = np.maximum(m.ask,c["spread_pips"]*.0001)+extra*.0001
            markets[extra] = m
        for priority,(minutes,rule,ratio) in enumerate(RULES):
            data = indicators(frame,minutes)
            for name,stamp,sign,stop in setups(data):
                if name!=rule or not math.isfinite(stop) or stop<=0:
                    continue
                for extra,m in markets.items():
                    trade = m.path(stamp,sign,stop,ratio)
                    if trade:
                        pools[extra].append(dict(trade,priority=priority,
                                                 profile=f"{rule} {minutes}min {ratio}R"))
    for paths in pools.values():
        paths.sort(key=lambda p:(p["entry"],p["priority"],p["symbol"]))
    return pools,coverage


def replay(paths,contracts,initial,risk,step):
    balance = peak = float(initial)
    busy = day = week = None
    dd = 0.
    refused = conflicts = paused = 0
    trades = []
    for p in paths:
        t = p["entry"]
        if busy is not None and t<=busy:
            conflicts += 1
            continue
        if day != t.date():
            day, day_start = t.date(),balance
        if week != t.isocalendar()[:2]:
            week, week_start = t.isocalendar()[:2],balance
        room = min(balance-day_start*(1-DAY),balance-week_start*(1-WEEK))
        if room<=1e-9:
            paused += 1
            continue
        c = contracts[p["symbol"]]
        minimum,inc = step or c["minimo"],step or c["passo"]
        cap = min(c["maximo"],balance*c["alavancagem"]/(5*p["price"]),
                  min(room,balance*risk)/(5*p["risk"]))
        if cap<minimum:
            refused += 1
            continue
        units = int(minimum+math.floor((cap-minimum)/inc)*inc)
        busy = p["exit"]
        partial = 0
        booked = 0.
        if "piece" in p:
            # Both legs must be legal. Book the first at its actual execution date.
            candidate = int(minimum + math.floor((units/2-minimum)/inc)*inc)
            if candidate>=minimum and units-candidate>=minimum and (units-candidate-minimum)%inc==0:
                partial = candidate
                piece = p["piece"]
                if piece["exit"].date()!=day:
                    day, day_start = piece["exit"].date(),balance
                if piece["exit"].isocalendar()[:2]!=week:
                    week, week_start = piece["exit"].isocalendar()[:2],balance
                booked = partial*5*piece["profit"]
                balance += booked
                peak = max(peak,balance)
                dd = max(dd,100*(1-balance/peak))
        # Rebase on the pre-exit balance when a position crosses a boundary.
        if busy.date()!=day:
            day,day_start = busy.date(),balance
        if busy.isocalendar()[:2]!=week:
            week,week_start = busy.isocalendar()[:2],balance
        pnl = (units-partial)*5*p["profit"]
        balance += pnl
        peak = max(peak,balance)
        dd = max(dd,100*(1-balance/peak))
        trades.append(dict(par=p["symbol"],perfil=p["profile"],entrada=str(t),saida=str(busy),
                           lado=p["side"],motivo=p["reason"],unidades=units,risco_rs=5*units*p["risk"],
                           resultado=pnl+booked,saldo=balance))
        if partial:
            trades[-1].update(parcial=partial,saida_parcial=str(piece["exit"]),resultado_parcial=booked)
        if balance<=0:
            break
    return dict(saldo=balance,queda_pct=dd,recusas=refused,conflitos=conflicts,
                pausas=paused,operacoes=len(trades),ganhos=sum(1 for x in trades if x["resultado"]>0)),trades


def statistics(trades,initial,start,end,draws=5000):
    months = pd.date_range(start,end,freq="MS",inclusive="left")
    balances = pd.Series(float(initial),index=months)
    for trade in trades:
        dt = pd.Timestamp(trade["saida"])
        balances.loc[dt.to_period("M").start_time:] = trade["saldo"]
    returns = np.diff(np.r_[initial,balances])/np.r_[initial,balances.iloc[:-1]].clip(min=.000001)
    monthly = [dict(mes=str(m.date())[:7],saldo=b,retorno_pct=100*r)
               for m,b,r in zip(months,balances,returns)]
    if not trades:
        return monthly,dict(p5=None,mediana=None,p95=None,perda_pct=None,metade_pct=None,zero_pct=None)
    # Reamostrar meses completos, mantendo os meses sem operações.
    rng = np.random.default_rng(1316651)
    paths = initial*np.cumprod(np.maximum(0,1+rng.choice(returns,(draws,len(months)))),axis=1)
    last = paths[:,-1]
    lo,mid,hi = np.percentile(last,[5,50,95])
    return monthly,dict(p5=lo,mediana=mid,p95=hi,perda_pct=100*np.mean(last<initial-1e-8),
                        zero_pct=100*np.mean(last<=0),metade_pct=100*np.mean(paths.min(axis=1)<=initial/2))


def report(pools,contracts,coverage,years,out):
    rows,ledger,months = [],[],[]
    start = END-pd.DateOffset(years=years)
    for extra,paths in pools.items():
        for initial in (200,100):
            for step in (0,100,10):
                for risk in (.005,.0025,.01):
                    key = dict(id=len(rows)+1,banca=initial,minimo=step or "MT5",risco_pct=100*risk,extra=extra)
                    summary,trades = replay(paths,contracts,initial,risk,step)
                    monthly,mc = statistics(trades,initial,start,END)
                    rows.append(dict(**key,**summary,**mc))
                    ledger.extend(dict(id=key["id"],**t) for t in trades)
                    months.extend(dict(id=key["id"],**m) for m in monthly)
    out.mkdir(exist_ok=True,parents=True)
    for name,data in (("cenarios",rows),("operacoes",ledger),("mensal",months),("contratos",coverage)):
        pd.DataFrame(data).to_csv(out/f"{name}.csv",index=False,encoding="utf-8-sig",sep=";",decimal=",")
    payload = json.dumps(dict(rows=rows,months=months,coverage=coverage),allow_nan=False)
    template = Path(__file__).with_suffix(".html").read_text()
    (out/"painel.html").write_text(template.replace("__DATA__",payload))


if __name__=="__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("spec",type=Path)
    parser.add_argument("--check",action="store_true")
    parser.add_argument("--years",type=int,choices=(3,4,5))
    parser.add_argument("--root",type=Path)
    parser.add_argument("--out",type=Path)
    args = parser.parse_args()
    contracts = specs(args.spec)
    if not args.check:
        if not all((args.root,args.out,args.years)):
            parser.error("Informe --root, --out e --years")
        pools,coverage = candidates(args.root,args.years,contracts)
        report(pools,contracts,coverage,args.years,args.out)
