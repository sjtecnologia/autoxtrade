"""Independent M30 paper accounts. No terminal or order interface."""
import argparse
import json
import math
from pathlib import Path
from urllib.request import urlopen

import numpy as np
import pandas as pd

from paper.markets_grid import grid
from paper.elite import URL, benchmark
from paper.expansion import FUTURE
from paper.focus import PERIODS, START, END

ASSETS = "XAUUSD XAGUSD NAS100 SP500 DJ30 BTCUSD ETHUSD EURUSD GBPUSD AUDUSD NZDUSD USDJPY USDCHF USDCAD".split()
FX=5.
RISK=.005


def load(folder,c):
    if c.asset not in ASSETS:
        raise ValueError("Código desconhecido")
    numbers=[c.point,c.tick,c.minimum,c.step,c.maximum,c.factor,c.buy,c.sell,c.reference,c.spread]
    if not all(math.isfinite(n) and n>0 for n in numbers) or c.maximum<c.minimum or c.inverse not in (0,1) or not (0<=c.stops<c.reference):
        raise ValueError("Contrato inválido")
    f=pd.read_csv(folder/(c.asset+".csv"),sep=";").set_index("time")
    f.index=pd.to_datetime(f.index,format="%Y.%m.%d %H:%M")
    f=f[["open","high","low","close","spread"]].astype(float)
    if (len(f)!=c.rows or not len(f) or not f.index.is_monotonic_increasing or f.index.has_duplicates or
        (f.index.minute%30).any() or not np.isfinite(f.values).all() or (f.low<=0).any() or
        (f.spread<0).any() or (f.high<f[["open","close","low"]].max(axis=1)).any() or
        (f.low>f[["open","close","high"]].min(axis=1)).any()):
        raise ValueError("Velas inválidas")
    return f


def coverage(f,left,right):
    w=f[(f.index>=left)&(f.index<right)]
    months=pd.period_range(left,right-pd.Timedelta(days=1),freq="M")
    counts=w.groupby(w.index.to_period("M")).size().reindex(months,fill_value=0)
    return bool(len(w) and counts.min()>=450 and w.index[0]-left<=pd.Timedelta(days=6)
                and right-w.index[-1]<=pd.Timedelta(days=6)
                and w.index.to_series().diff().max()<=pd.Timedelta(days=6))


def opening(f,local,hour,minute):
    day=local.normalize()
    first=(local.hour==hour)&(local.minute==minute)
    hi=f.high.where(first).groupby(day).ffill()
    lo=f.low.where(first).groupby(day).ffill()
    elapsed=local.hour*60+local.minute-hour*60-minute
    side=(f.close>hi).astype(int)-(f.close<lo).astype(int)
    side=side.where((elapsed>=30)&(elapsed<=120)&(local.weekday<5),0)
    return side.where(side.ne(0).groupby(day).cumsum()==1,0)


def indicators(f,zone):
    h,l,p=f.high,f.low,f.close
    atr=pd.concat([h-l,(h-p.shift()).abs(),(l-p.shift()).abs()],axis=1).max(axis=1).rolling(14).mean()
    slow=p.rolling(100).mean()
    fast=p.rolling(20).mean()
    z=(p-fast)/p.rolling(20).std().replace(0,np.nan)
    def side(up,down):
        return up.astype(int)-down.astype(int)
    trend=side((fast>slow)&(p>fast)&(p.shift()<=fast.shift()),
               (fast<slow)&(p<fast)&(p.shift()>=fast.shift()))
    breakout=side(p>h.shift().rolling(24).max(),p<l.shift().rolling(24).min())
    breakout=breakout.where(atr>atr.rolling(48).median(),0)
    revert=side((z.shift()<-2)&(z>=-2),(z.shift()>2)&(z<=2))
    eff=p.diff(20).abs()/p.diff().abs().rolling(20).sum().replace(0,np.nan)
    regime=trend.where(eff>=.35,revert.where(eff<=.2,breakout))
    clock=f.index.tz_localize(zone,ambiguous="NaT",nonexistent="NaT")
    london=opening(f,clock.tz_convert("Europe/London").tz_localize(None),8,0)
    ny=opening(f,clock.tz_convert("America/New_York").tz_localize(None),9,30)
    rules=pd.DataFrame({"Tendência":trend,"Rompimento":breakout,"Retorno à média":revert,
                        "Londres":london,"Nova York":ny,"Regime":regime})
    # M30 is indexed by opening time. Delay every signal and spread estimate.
    ready=(f.index.to_series().diff()==pd.Timedelta(minutes=30))&(f.index.hour>=6)&(f.index.hour<20)
    rules=rules.shift(1,fill_value=0)
    rules.loc[~ready,:]=0
    return rules,atr.shift().to_numpy()


class Market:
    def __init__(self,f,c,zone):
        self.c=c
        self.index=f.index
        self.time=list(f.index)
        self.o,self.h,self.l,self.close=f[["open","high","low","close"]].to_numpy().T
        self.rules,self.atr=indicators(f,zone)
        self.spread=(f.spread.shift()*c.point).where(lambda x:x>0,c.spread).clip(lower=c.tick).to_numpy()

    def value(self,price):
        return FX*self.c.factor/(price if self.c.inverse else 1.)

    def path(self,i,s,stress,end,fee):
        c=self.c
        slip=c.tick
        width=self.spread[i]*stress
        distance=math.ceil(2*self.atr[i]/c.tick)*c.tick
        if distance<=0 or width>distance*.25 or distance-width-slip<c.stops:
            return None
        entry=self.o[i]+(width if s>0 else 0)+s*slip
        stop,goal=entry-s*distance,entry+s*2*distance
        if min(stop,goal)<=slip:
            return None
        risk=(distance+slip)*self.value(stop-s*slip)+fee*FX
        margin=(c.buy if s>0 else c.sell)*FX*max(1.,entry/c.reference)
        marks=[]
        collision=False
        for j in range(i,min(end,i+12)):
            add=self.spread[j]*stress if s<0 else 0
            op=self.o[j]+add
            adverse=(self.l[j] if s>0 else self.h[j])+add
            favorable=(self.h[j] if s>0 else self.l[j])+add
            hit=s*(adverse-stop)<=0
            win=s*(favorable-goal)>=0
            if s*(op-stop)<=0:
                price,reason=op,"gap"
            elif s*(op-goal)>=0:
                price,reason=goal,"alvo"
            elif self.time[j].date()!=self.time[i].date():
                price,reason=op,"lacuna"
            elif hit:
                price,reason=stop,"stop"
                collision=win
            elif win:
                price,reason=goal,"alvo"
            else:
                price=self.close[j]+add
                reason="tempo" if self.time[j].hour>=20 or j==i+11 or j==end-1 else ""
            price-=s*slip
            marks.append(s*(price-entry)*self.value(price)-fee*FX)
            if reason:
                break
        return (i,j,s,risk,margin,np.asarray(marks),reason,collision)


def simulate(m,paths,bank,ledger=None):
    c=m.c
    balance=peak=float(bank)
    last=-1
    dd=0.
    count=wins=refused=clashes=overnight=0
    floors=[]
    for i,j,s,risk,margin,marks,reason,both in paths:
        floors.append(max(risk/RISK,margin)*c.minimum)
        if i<=last or balance<=0:
            continue
        cap=min(c.maximum,balance*RISK/risk,balance/margin)
        if cap<c.minimum:
            refused+=1
            continue
        lots=c.minimum+math.floor((cap-c.minimum)/c.step)*c.step
        equity=balance+marks*lots
        peaks=np.maximum(peak,np.maximum.accumulate(equity))
        dd=max(dd,100*(1-equity/peaks).max())
        peak=peaks[-1]
        pnl=lots*marks[-1]
        balance=equity[-1]
        count+=1
        wins+=int(pnl>0)
        clashes+=int(both)
        overnight+=int(m.time[i].date()!=m.time[j].date())
        last=j
        if ledger is not None:
            ledger.append(dict(entrada=m.time[i],vela_saida=m.time[j],lado=s,lotes=lots,
                               risco=lots*risk,motivo=reason,ambigua=both,pnl=pnl,saldo=balance))
    return dict(operacoes=count,ganhos=wins,recusas=refused,duplas=clashes,pernoites=overnight,
                saldo=balance,retorno=100*(balance/bank-1),queda=dd,
                piso=min(floors,default=None),mediana=np.median(floors) if floors else None)


def evaluate(f,c,zone,rates,fee,periods=PERIODS):
    m=Market(f,c,zone)
    results,log=[],[]
    for name,lo,hi in periods:
        left,right=m.index.searchsorted([lo,hi])
        ok=coverage(f,lo,hi)
        selic=benchmark(rates,lo,hi) if rates else None
        for rule in m.rules:
            side=m.rules[rule].to_numpy()
            entries=left+np.flatnonzero(side[left:right])
            for stress in (1.,1.5):
                paths=[]
                for i in entries:
                    if not np.isfinite(m.atr[i]):
                        continue
                    p=m.path(i,int(side[i]),stress,right,fee)
                    if p is not None:
                        paths.append(p)
                params=dict(ativo=c.asset,simbolo=c.symbol,regra=rule,periodo=name,spread=stress)
                rr,ll=grid(m,paths,params,ok,selic,len(entries))
                results.extend(rr)
                log.extend(ll)
    return results,log


def summarize(df):
    keys=["ativo","simbolo","regra","banca"]
    if "modelo" in df:
        keys+=["modelo","risco_pct"]
    summary=[]
    for ident,g in df.groupby(keys):
        if len(g)!=6 or g.duplicated(["periodo","spread"]).any():
            raise ValueError("Rodada incompleta")
        row=dict(zip(keys,ident))
        for (period,stress),v in g.set_index(["periodo","spread"]).iterrows():
            pref=period+("_stress" if stress>1 else "")
            for field in ["retorno","queda","operacoes","selic","saldo","mediana","recusas","piso"]:
                row[pref+"_"+field]=v[field]
            if "p75" in v:
                for field in ("p75","p90"):
                    row[pref+"_"+field]=v[field]
        for period in ("Desenvolvimento","Validação"):
            window=g[g.periodo==period]
            row[period+"_ok"]=bool(len(window)==2 and window.cobertura.all() and not window.pernoites.any())
        valid=g.cobertura.all() and not g.pernoites.any()
        passed=valid and g.operacoes.min()>=50 and g.queda.max()<=10 and g.selic.notna().all() and (g.retorno>g.selic).all()
        row.update(valido=bool(valid),passou=bool(passed))
        summary.append(row)
    return pd.DataFrame(summary)


def ranking(summary):
    groups=["modelo","risco_pct","banca"]
    # Choose a rule per asset on development only. Re-evaluate on validation.
    candidates=summary[summary.Desenvolvimento_ok & (summary.Desenvolvimento_operacoes>=50)
        & (summary.Desenvolvimento_stress_operacoes>=50)
        & (summary.Desenvolvimento_queda<=10)&(summary.Desenvolvimento_stress_queda<=10)].copy()
    candidates["treino"]=candidates[["Desenvolvimento_retorno","Desenvolvimento_stress_retorno"]].min(axis=1)
    winners=candidates.sort_values(["treino","regra"],ascending=[False,True]).drop_duplicates(groups+["ativo"]).copy()
    winners["validacao_pior"]=winners[["Validação_retorno","Validação_stress_retorno"]].min(axis=1)
    winners["excesso_selic_pp"]=winners.validacao_pior-winners.Validação_selic
    enough=winners.Validação_ok&(winners.Validação_operacoes>=50)&(winners.Validação_stress_operacoes>=50)
    winners["posicao"]=winners.validacao_pior.where(enough).groupby([winners[k] for k in groups]).rank(method="min",ascending=False)
    return winners.sort_values(groups+["posicao","ativo"])


def get_rates(out,cache,cut=END):
    try:
        if cache:
            raw=cache.read_bytes()
        else:
            url=URL.replace("30/11/2026",(cut-pd.Timedelta(days=1)).strftime("%d/%m/%Y"))
            with urlopen(url,timeout=15) as response:
                raw=response.read()
        records=json.loads(raw)
        if benchmark(records,START,END) is not None:
            (out/"selic.json").write_bytes(raw)
            return records
    except (OSError,ValueError,TypeError,KeyError) as e:
        print("Selic indisponível",e)
    return []


def run(src,out,zone,fee,cache=None):
    if not np.isfinite(fee) or fee<0:
        raise ValueError("Comissão inválida")
    if (src/"done.txt").read_text().strip()!="1316651":
        raise ValueError("Exportação da demo incorreta")
    contracts=pd.read_csv(src/"contracts.csv",sep=";",encoding="cp1252")
    if contracts.asset.duplicated().any() or contracts.symbol.duplicated().any():
        raise ValueError("Instrumentos repetidos. Confira Overrides.")
    report=pd.read_csv(src/"status.csv",sep=";",encoding="cp1252").fillna("")
    cut=pd.Timestamp.now(tz=zone).tz_localize(None).normalize().replace(day=1)
    future=cut>FUTURE
    rates=get_rates(out,cache,cut if future else END)
    rows,log=[],[]
    for c in contracts.itertuples():
        print(c.asset,c.symbol,flush=True)
        mask=report.asset==c.asset
        try:
            f=load(src,c)
            periods=(*PERIODS,("Futuro",FUTURE,cut)) if future and f.index[-1]>=FUTURE else PERIODS
            rr,ll=evaluate(f,c,zone,rates,fee,periods)
            rows.extend(rr)
            log.extend(ll)
            report.loc[mask,"status"]="Completo" if coverage(f,START,END) else "Histórico parcial"
            report.loc[mask,"sem_spread_pct"]=100*(f.spread<=0).mean()
        except (ValueError,OSError,KeyError) as e:
            report.loc[mask,"status"]="Falha nos dados"
            print("Não processado",c.asset,str(e),flush=True)
    df=pd.DataFrame(rows)
    report["exportador"]="V2" if "method" in contracts else "V1"
    summary=summarize(df[df.periodo!="Futuro"]) if rows else pd.DataFrame()
    if rows:
        ranks=ranking(summary)
        ranks.to_csv(out/"ranking.csv",index=False,sep=";",decimal=",",encoding="utf-8-sig",float_format="%.8f")
        summary=summary.merge(ranks[["ativo","regra","modelo","risco_pct","banca","posicao","validacao_pior","excesso_selic_pp"]],
            on=["ativo","regra","modelo","risco_pct","banca"],how="left",validate="1:1")
        capital=df[(df.banca==200)&(df.periodo=="Completo")][["ativo","regra","modelo","minimo","passo",
                    "risco_pct","spread","sinais","filtrados","piso","mediana","p75","p90","cobertura"]]
        capital.to_csv(out/"capital.csv",index=False,sep=";",decimal=",",encoding="utf-8-sig",float_format="%.8f")
    if rows and (df.periodo=="Futuro").any():
        df[df.periodo=="Futuro"].to_csv(out/"futuro.csv",index=False,sep=";",decimal=",",encoding="utf-8-sig")
    for name,table in [("cobertura",report),("contratos",contracts),("cenarios",df),
                       ("resumo",summary),("diario",pd.DataFrame(log,columns=["ativo","simbolo","regra","banca","modelo","risco_pct","periodo","spread","entrada","vela_saida","lado","lotes","risco","motivo","ambigua","pnl","saldo"]))]:
        table.to_csv(out/(name+".csv"),index=False,sep=";",decimal=",",encoding="utf-8-sig",float_format="%.8f")
    template=Path(__file__).with_suffix(".html").read_text()
    for k,v in (("DATA",summary),("STATUS",report)):
        template=template.replace("__"+k+"__",v.to_json(orient="records").replace("<",r"\u003c"))
    (out/"mercados.html").write_text(template.replace("__FEE__",str(fee)).replace("__ZONE__",zone))
    print(len(df),"simulações",flush=True)


if __name__=="__main__":
    from zoneinfo import ZoneInfo
    p=argparse.ArgumentParser()
    p.add_argument("src",type=Path)
    p.add_argument("out",type=Path)
    p.add_argument("--zone",default="Europe/Athens")
    p.add_argument("--fee",type=float,default=0.)
    p.add_argument("--cache",type=Path)
    args=p.parse_args()
    ZoneInfo(args.zone)
    run(args.src,args.out,args.zone,args.fee,args.cache)
