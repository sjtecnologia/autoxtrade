"""Sizing grid in equivalent standard lots. Hypothetical steps are isolated."""
import math

import numpy as np
from numba import njit

BANKS=(100,200,500,1000,2000,5000)
RISKS=(.0025,.005,.01)
MODELS={"MT5":1,"Fracionado":10,"Cent":100}


def pack(m,paths):
    data=np.zeros((len(paths),19),dtype=float)
    for n,(i,j,_,risk,margin,marks,_,collision) in enumerate(paths):
        data[n,:7]=i,j,risk,margin,len(marks),collision,m.time[i].date()!=m.time[j].date()
        data[n,7:7+len(marks)]=marks
    return data


@njit
def replay(data,bank,rate,minimum,step,maximum,journal):
    balance=float(bank)
    peak=balance
    last=-1
    count=wins=refused=clashes=overnight=0
    dd=0.
    for k in range(len(data)):
        i,j,risk,margin=data[k,0],data[k,1],data[k,2],data[k,3]
        if i<=last or balance<=0:
            continue
        cap=min(maximum,balance*rate/risk,balance/margin)
        if cap<minimum:
            refused+=1
            continue
        lots=minimum+math.floor((cap-minimum)/step)*step
        pnl=0.
        for n in range(int(data[k,4])):
            pnl=data[k,7+n]*lots
            equity=balance+pnl
            peak=max(peak,equity)
            dd=max(dd,100*(1-equity/peak))
        balance+=pnl
        if len(journal):
            journal[count,0]=k
            journal[count,1]=lots
            journal[count,2]=pnl
            journal[count,3]=balance
        count+=1
        wins+=int(pnl>0)
        clashes+=int(data[k,5])
        overnight+=int(data[k,6])
        last=int(j)
    return count,wins,refused,clashes,overnight,balance,dd


def thresholds(data,rate,minimum):
    if not len(data):
        return (None,)*4
    req=np.sort(np.maximum(data[:,2]/rate,data[:,3])*minimum)
    # A threshold must cover at least ceil(N*p) observed opportunities.
    return tuple(math.ceil(req[max(0,math.ceil(len(req)*p)-1)]*100)/100 for p in (0,.5,.75,.9))


def grid(m,paths,params,ok,selic,signals):
    data=pack(m,paths)
    results,logs=[],[]
    for rate in RISKS:
        for model,div in MODELS.items():
            minimum,step=m.c.minimum/div,m.c.step/div
            low,p50,p75,p90=thresholds(data,rate,minimum)
            for bank in BANKS:
                key=dict(**params,banca=bank,risco_pct=rate*100,modelo=model)
                record=(params["periodo"] in ("Completo","Futuro") and params["spread"]==1
                        and bank==200 and rate==.005)
                journal=np.empty((len(paths) if record else 0,4))
                n,w,r,col,night,bal,dd=replay(data,bank,rate,minimum,step,m.c.maximum,journal)
                results.append(dict(**key,operacoes=n,ganhos=w,recusas=r,duplas=col,
                    pernoites=night,saldo=bal,retorno=100*(bal/bank-1),queda=dd,
                    piso=low,mediana=p50,p75=p75,p90=p90,minimo=minimum,passo=step,
                    cobertura=ok,selic=selic,sinais=signals,filtrados=signals-len(paths)))
                for k,lots,pnl,balance in journal[:n]:
                    i,j,s,risk,_,_,reason,both=paths[int(k)]
                    logs.append(dict(**key,entrada=m.time[i],vela_saida=m.time[j],lado=s,lotes=lots,
                        risco=lots*risk,motivo=reason,ambigua=both,pnl=pnl,saldo=balance))
    return results,logs
