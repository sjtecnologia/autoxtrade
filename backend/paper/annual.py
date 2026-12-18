"""Offline, fixed hypotheses. No channel to a trading terminal."""
import argparse
from collections import defaultdict
from pathlib import Path
import json
import numpy as np
import pandas as pd

from paper.collect_eurusd import USD_PAIRS
from paper.eurusd_lab import load_m5
from paper.small_account import Costs, PIP, spread, rollover, indicators, evaluate_entry
from paper.portfolio import simulate

START, SPLIT, END = map(pd.Timestamp, ("2025-12-01","2026-08-01","2026-12-01"))
PERIODS = {"Desenvolvimento":(START,SPLIT), "Validação":(SPLIT,END)}


def setups(data):
    hi = data.high.shift().rolling(20).max()
    lo = data.low.shift().rolling(20).min()
    slope = data.ma20.diff(5)
    possible = ((data.didi_buy_signal | data.didi_sell_signal)
                & (data.ADX_14 >= 23) & (data.ADX_14.diff() > 0)
                & (data.bb_width.diff() > 0))
    for i in np.flatnonzero(possible.to_numpy()):
        signal = evaluate_entry(data.iloc[max(0,i-29):i+1], chart_candles=0, _prepared=True)
        if signal:
            yield "DiDi", data.index[i], 1 if signal.direction=="buy" else -1, float(signal.stop_loss)
    for name, up, down in (
        ("Rompimento", data.close>hi, data.close<lo),
        ("Retração", (slope>0)&(data.low<=data.ma20)&(data.close>data.ma20)&(data.close>data.open),
         (slope<0)&(data.high>=data.ma20)&(data.close<data.ma20)&(data.close<data.open))):
        for i in np.flatnonzero((up|down).to_numpy()):
            sign = 1 if up.iloc[i] else -1
            yield name, data.index[i], sign, data.close.iloc[i]-sign*1.5*data.ATRr_14.iloc[i]


class Market:
    def __init__(self, frame, symbol, costs, split=SPLIT):
        self.frame, self.symbol, self.costs = frame, symbol, costs
        self.open, self.high, self.low, self.close = frame[["open","high","low","close"]].to_numpy().T
        self.ask = np.array([spread(h,costs.extra_pips) for h in frame.index.hour])
        self.positions = {t:i for i,t in enumerate(frame.index)}
        self.split = frame.index.searchsorted(split)

    def path(self, stamp, sign, stop, ratio):
        i=self.positions.get(stamp)
        if i is None:
            return None
        end=self.split if i<self.split else len(self.frame)
        slip=self.costs.slip_pips*PIP
        entry=self.open[i]+sign*slip+(self.ask[i] if sign==1 else 0)
        risk=sign*(entry-stop)
        if risk<=0:
            return None
        target=entry+sign*risk*ratio
        # Resolve in M5 order. An ambiguous bar is charged to the stop.
        for k in range(i,end,512):
            window=slice(k,min(k+512,end))
            if sign==1:
                loss=self.low[window]<=stop
                win=self.high[window]>=target
            else:
                loss=self.high[window]+self.ask[window]>=stop
                win=self.low[window]+self.ask[window]<=target
            hits=np.flatnonzero(loss|win)
            if len(hits):
                j=k+int(hits[0])
                opened=self.open[j]+(self.ask[j] if sign<0 else 0)
                if loss[hits[0]]:
                    reason,price="SL",sign*min(sign*stop,sign*opened)
                else:
                    reason,price="TP",target
                break
        else:
            j=end-1
            reason,price="fim",self.close[j]+(self.ask[j] if sign<0 else 0)
        exit_time=self.frame.index[j]
        pnl=sign*(price-entry)-slip+rollover(stamp,exit_time,sign,self.costs)
        return dict(entry=stamp,exit=exit_time,price=entry,side="buy" if sign>0 else "sell",
                    risk=risk+slip,profit=pnl,reason=reason,symbol=self.symbol)


def run(files, output, swaps, extra=0):
    output.mkdir(parents=True,exist_ok=True)
    pools=defaultdict(list)
    coverage=[]
    for symbol,path in files.items():
        frame=load_m5(path,symbol,completed_year=True)
        frame=frame[(frame.index>=START)&(frame.index<END)]
        counts=frame.resample("MS").size()
        gaps=frame.index.to_series().diff()
        if len(counts)!=12 or counts.min()<4500 or gaps.max()>pd.Timedelta(days=5):
            raise ValueError(f"Histórico anual insuficiente em {symbol}")
        long,short=swaps.get(symbol,(0,0))
        costs=Costs(long_points=long,short_points=short,extra_pips=extra)
        market=Market(frame,symbol,costs)
        coverage.append(dict(par=symbol,velas=len(frame),intervalos_acima_de_5min=sum(gaps>pd.Timedelta(minutes=5)),
                             swap_compra=long,swap_venda=short,estimado_zero=symbol not in swaps))
        for label,minutes in (("M15",15),("M30",30),("H1",60),("H4",240)):
            print(symbol,label,flush=True)
            data=indicators(frame,minutes)
            for name,stamp,sign,stop in setups(data):
                period="Desenvolvimento" if stamp<SPLIT else "Validação"
                for ratio in (1.5,2.,3.):
                    trade=market.path(stamp,sign,stop,ratio)
                    if trade:
                        pools[period,label,name,ratio].append(trade)
    rows=[]
    for period in PERIODS:
        for label in ("M15","M30","H1","H4"):
            for name in ("DiDi","Rompimento","Retração"):
                for ratio in (1.5,2.,3.):
                    for initial in (100,200):
                        for step in (10,100,1000):
                            result,log=simulate(pools[period,label,name,ratio],initial,step,Costs())
                            rows.append(dict(fase=period,tempo=label,entrada=name,alvo_R=ratio,banca=initial,
                                             minimo=step,fechadas=result["count"],ganhos=result["wins"],
                                             realizado=result["profit"],saldo=result["balance"],
                                             queda_pct=result["drawdown"],recusas=result["rejected"],
                                             conflitos=result["conflicts"],fim=sum(t["reason"]=="fim" for t in log)))
    for name,values in (("resultados",rows),("cobertura",coverage)):
        pd.DataFrame(values).to_csv(output/(name+".csv"),index=False,encoding="utf-8-sig",
                                    sep=";",decimal=",",float_format="%.6f")
    print("Resultados em",output)


if __name__=="__main__":
    p=argparse.ArgumentParser()
    p.add_argument("files",nargs="+",type=Path)
    p.add_argument("--out",required=True,type=Path)
    p.add_argument("--swaps",type=Path)
    p.add_argument("--extra",type=float,default=0)
    args=p.parse_args()
    swaps={"EURUSD.sd":[-8.207,4.327]}
    if args.swaps:
        swaps.update(json.loads(args.swaps.read_bytes()))
    files={}
    for path in args.files:
        payload=json.loads(path.read_bytes())
        symbols=[s for s in USD_PAIRS if s+"_M5" in payload]
        if len(symbols)!=1 or symbols[0] in files:
            p.error("Use um arquivo por par .sd, sem duplicatas")
        files[symbols[0]]=path
    run(files,args.out,swaps,args.extra)
