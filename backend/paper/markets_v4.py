"""Offline M15 comparisons, using the V3 execution and shared account engine."""
import argparse
import math
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pandas as pd

from paper.markets import START, END, FX, get_rates, benchmark, coverage, opening
from paper.markets_v3 import ASSETS, COSTS, path, replay
from trading.didi_strategy import _build_indicator_frame, evaluate_entry

STEP = pd.Timedelta(minutes=15)
KEY = ["perfil", "modelo", "banca", "risco_pct"]


def read_market(src, c):
    if c.asset not in ASSETS or c.inverse or not 0 <= c.stops < c.reference:
        raise ValueError("Contrato incompatível")
    vals = [c.minimum,c.maximum,c.step,c.tick,c.point,c.factor,c.reference,c.buy,c.sell,c.spread]
    if not np.isfinite(vals).all() or min(vals)<=0 or c.minimum>c.maximum:
        raise ValueError("Contrato inválido")
    f = pd.read_csv(src/(c.asset+".csv"),sep=";").set_index("time")
    f.index = pd.to_datetime(f.index, format="%Y.%m.%d %H:%M")
    f = f[["open","high","low","close","spread","volume"]].astype(float)
    if (len(f)!=c.rows or f.empty or not f.index.is_monotonic_increasing or f.index.has_duplicates
            or (f.index.minute%15).any() or not np.isfinite(f.values).all() or (f.low<=0).any()
            or (f.spread<0).any() or (f.volume<0).any() or f.volume.max()==0
            or (f.high<f[["open","low","close"]].max(axis=1)).any()
            or (f.low>f[["open","high","close"]].min(axis=1)).any()):
        raise ValueError("Confira as barras M15 de "+c.asset)
    return f


def calendar(src):
    try:
        events = pd.read_csv(src/"news.csv",sep=";")
        if events.empty or list(events.iloc[-1])!=["END","OK"]:
            return None
        events = events.iloc[:-1].drop_duplicates().copy()
        events.time = pd.to_datetime(events.time,format="%Y.%m.%d %H:%M")
        months = pd.period_range(START,END-STEP,freq="M")
        if not events["mode"].isin(["D","T"]).all() or not months.isin(events.time.dt.to_period("M")).all():
            return None
        return events
    except (OSError,ValueError,KeyError,AttributeError):
        return None


def news_mask(index, events):
    diff = np.zeros(len(index)+1, dtype=int)
    for t, mode in events.itertuples(index=False,name=None):
        left,right = ((t-2*STEP,t+2*STEP) if mode=="T"
                      else (t.normalize(),t.normalize()+pd.Timedelta(days=1)-pd.Timedelta(seconds=1)))
        diff[index.searchsorted(left)] += 1
        diff[index.searchsorted(right,side="right")] -= 1
    return diff.cumsum()[:-1]>0


def direction(f,hours):
    # Right labels make a candle available only on its closing boundary.
    g = f.close.resample(f"{hours}h",label="right",closed="left")
    p = g.last().where(g.count()==4*hours).dropna()
    avg = p.rolling(20).mean()
    result = (p>avg).astype(int)-(p<avg).astype(int)
    return result.reindex(f.index,method="ffill",tolerance=pd.Timedelta(hours=hours)).fillna(0)


def didi(f):
    ind = _build_indicator_frame(f.assign(timestamp=f.index).reset_index(drop=True))
    if ind is None or len(ind)<8:
        raise ValueError("DiDi indisponível. Confira pandas-ta e o histórico.")
    result = pd.Series(0,index=f.index)
    # Cheap preselection only. The original evaluator decides every candidate.
    candidates = (ind.didi_buy_signal|ind.didi_sell_signal)&(ind.ADX_14>=23)&(ind.ADX_14.diff()>0)
    for i in np.flatnonzero(candidates):
        signal = evaluate_entry(ind.iloc[max(0,i-79):i+1],_prepared=True,chart_candles=1)
        if signal:
            result.at[ind.timestamp.iloc[i]] = 1 if signal.direction=="buy" else -1
    return result.shift(1,fill_value=0)


def prepare(f,c,events,zone):
    h,l,p = f.high,f.low,f.close
    atr = pd.concat([h-l,(h-p.shift()).abs(),(l-p.shift()).abs()],axis=1).max(axis=1).rolling(14).mean().shift()
    spread = (f.spread*c.point).shift()
    proxy = spread.where(spread>0).rolling(960,min_periods=40).quantile(.9)
    spread = spread.where(spread>0,proxy.fillna(c.spread).clip(lower=c.spread)).clip(lower=c.tick)
    m = SimpleNamespace(c=c,time=list(f.index),atr=atr.to_numpy(),spread=spread.to_numpy(),
                        o=f.open.to_numpy(),h=h.to_numpy(),l=l.to_numpy(),close=p.to_numpy())
    up = h.shift(1).rolling(32).max()
    down = l.shift(1).rolling(32).min()
    breakout = ((p>up).astype(int)-(p<down).astype(int)).shift(1,fill_value=0)
    if c.asset=="BTCUSD":
        base = breakout
    else:
        local = f.index.tz_localize(zone,ambiguous="NaT",nonexistent="NaT").tz_convert("America/New_York")
        base = opening(f,local.tz_localize(None),9,30).shift(1,fill_value=0)
    d = didi(f)
    h1,h4 = direction(f,1), direction(f,4)
    high_volume = (f.volume>f.volume.shift().rolling(20).median()*1.2).shift(1,fill_value=False)
    prev = p.shift()
    resistance,support = up.shift(),down.shift()
    long_ok = (prev>resistance)|((resistance-prev)>=atr)
    short_ok = (prev<support)|((prev-support)>=atr)
    ready = ((f.index.to_series().diff()==STEP)&(f.index.hour>=6)&(f.index.hour<20)&
             (atr>0)&(f.volume.shift()>0))
    profiles = {}
    for name,side in (("DiDi",d),("Rompimento / NY",base)):
        raw = side.where(ready,0)
        aligned = raw.where((raw==h1)&(raw==h4),0)
        room = ((aligned>0)&long_ok)|((aligned<0)&short_ok)
        filtered = aligned.where(room&high_volume,0)
        profiles[name] = raw
        profiles[name+" MTF"] = aligned
        profiles[name+" MTF + SR + volume"] = filtered
        if events is not None:
            profiles[name+" completo"] = filtered.where(~news_mask(f.index,events),0)
    return m,pd.DataFrame(profiles)


def monte(trades,bank,seed=41):
    # Circular blocks of five observed account returns, same sample horizon.
    n = len(trades)
    if n<50:
        return {}
    pnl = np.array([t["resultado"] for t in trades])
    before = np.r_[bank,bank+np.cumsum(pnl[:-1])]
    returns = pnl/before
    rng = np.random.default_rng(seed)
    finals,half,ruin = [],0,0
    for _ in range(20):
        pos = rng.integers(0,n,size=(100,(n+4)//5,1))
        ix = ((pos+np.arange(5))%n).reshape(100,-1)[:,:n]
        paths = np.cumprod(np.maximum(0,1+returns[ix]),axis=1)
        finals.extend(paths[:,-1])
        half += (paths.min(axis=1)<=.5).sum()
        ruin += (paths.min(axis=1)<=0).sum()
    return dict(perda_pct=100*np.mean(np.array(finals)<1-1e-12),metade_pct=half/20,
                zero_pct=ruin/20,p05=bank*np.quantile(finals,.05),mediana=bank*np.median(finals))


def select(train):
    agg = train.groupby(KEY).agg(pior=("retorno","min"),n=("operacoes","min"),
                                queda_max=("queda","max"),noites=("pernoites","max"),
                                custos=("spread","nunique"),ok=("cobertura","all")).reset_index()
    valid = agg.query("ok and custos==2 and n>=50 and queda_max<=10 and noites==0 and pior>0")
    return valid.sort_values(["pior","perfil"],ascending=[False,True]).drop_duplicates(KEY[1:])


def windows():
    for year in (2024,2025):
        cut = pd.Timestamp(year,12,1)
        yield year,"Treino",cut-pd.DateOffset(years=3),cut
        yield year,"Teste",cut,cut+pd.DateOffset(years=1)


def run(src,out,fee,zone,cache):
    if (src/"done.txt").read_bytes().strip()!=b"1316651" or not math.isfinite(fee) or fee<0:
        raise ValueError("Use a exportação demo e comissão válida")
    contracts = pd.read_csv(src/"contracts.csv",sep=";",encoding="cp1252")
    if len(contracts)!=4 or set(contracts.asset)!=set(ASSETS) or contracts.symbol.duplicated().any():
        raise ValueError("Exportação incompleta. Confira BTCUSD, NAS100, SP500 e DJ30 na aba Experts.")
    events = calendar(src)
    print("Agenda USD", "disponível" if events is not None else "incompleta, perfis de notícias omitidos",flush=True)
    rates = get_rates(out,cache)
    markets, audit = {}, []
    for c in contracts.itertuples():
        print("Indicadores",c.asset,flush=True)
        f = read_market(src,c)
        m,profiles = prepare(f,c,events,zone)
        markets[c.asset] = (f,m,profiles)
        audit.append(dict(ativo=c.asset,simbolo=c.symbol,barras=len(f),inicio=f.index.min(),
                          fim=f.index.max(),minimo=c.minimum,passo=c.step,spread_ausente_pct=100*(f.spread==0).mean(),
                          agenda=events is not None,comissao_usd_lote=fee,fuso=zone))
    rows,capital,log,walk = [],[],[],[]
    for year,phase,lo,hi in windows():
        print(phase,lo.date(),hi.date(),flush=True)
        ok = all(coverage(f,lo,hi) and f.loc[(f.index>=lo)&(f.index<hi)].resample("MS").size().min()>=900
                 for f,_,_ in markets.values())
        ref = benchmark(rates,lo,hi) if rates else None
        start = len(rows)
        for cost in COSTS:
            seqs = {name:[] for name in profiles}
            for f,m,signals in markets.values():
                end = f.index.searchsorted(hi)
                cache_paths = {}
                for name in signals:
                    s = signals[name].to_numpy()
                    candidates = np.flatnonzero(s[f.index.searchsorted(lo):end])+f.index.searchsorted(lo)
                    floors = []
                    for i in candidates:
                        k = (i,int(s[i]))
                        if k not in cache_paths:
                            cache_paths[k] = path(m,*k,end,cost,fee,True)
                        t = cache_paths[k]
                        if t is not None:
                            seqs[name].append(t)
                            floors.append((t.risk*m.c.minimum,t.margin*m.c.minimum))
                    for rate in (.005,.01):
                        need = [max(r/rate,b) for r,b in floors]
                        capital.append(dict(fase=phase,ano=year+1,perfil=name,ativo=m.c.asset,
                            risco_pct=100*rate,spread=cost[0],sinais=len(candidates),aceitos_teoricos=len(need),
                            piso=min(need,default=None),p50=np.median(need) if need else None,
                            p90=np.quantile(need,.9) if need else None))
            for name,seq in seqs.items():
                seq.sort(key=lambda t:(t.start,t.asset))
                for bank in (100,200):
                    for rate in (.005,.01):
                        for model,div in (("MT5",1),("Cent hipotética",100)):
                            key = dict(fase=phase,ano=year+1,perfil=name,banca=bank,risco_pct=rate*100,
                                       modelo=model,spread=cost[0],ticks=cost[1])
                            trades = []
                            row = replay(seq,bank,rate,div,set(),trades,key)
                            if phase=="Teste":
                                row.update(monte(trades,bank))
                                log.extend(trades)
                            rows.append(dict(**row,cobertura=ok,selic=ref,inicio=lo,fim_exclusivo=hi))
        frame = pd.DataFrame(rows[start:])
        if phase=="Treino":
            chosen = select(frame)
        else:
            matched = frame.merge(chosen[KEY+["pior"]],on=KEY,how="left")
            for keys,group in matched.groupby(KEY[1:]+["spread"]):
                winners = group[group.pior.notna()]
                if winners.empty:
                    walk.append(dict(zip(KEY[1:]+["spread"],keys),ano=year+1,perfil="Sem seleção"))
                else:
                    walk.append(winners.iloc[0].to_dict())
    df = pd.DataFrame(rows)
    test = df[df.fase=="Teste"].copy()
    test["aprovado"] = (test.cobertura & (test.operacoes>=50) & (test.queda<=10) &
                        (test.pernoites==0) & (test.retorno>pd.to_numeric(test.selic)))
    summary = test.groupby(KEY).agg(pior_retorno=("retorno","min"),maior_queda=("queda","max"),
            min_operacoes=("operacoes","min"),aprovado=("aprovado","all")).reset_index()
    journal = pd.DataFrame(log)
    stats = pd.DataFrame()
    if log:
        journal["hora"] = journal.entrada.dt.hour
        journal["mes"] = journal.entrada.dt.strftime("%Y-%m")
        journal["R"] = journal.resultado/journal.risco_rs
        stats = journal.groupby(KEY+["ano","spread","ativo","hora","lado"]).agg(
            operacoes=("R","size"),media_R=("R","mean"),resultado=("resultado","sum"),
            acerto_pct=("R",lambda s:100*(s>0).mean())).reset_index()
    selected = pd.DataFrame(walk)
    for name,data in (("cenarios",df),("diario",journal),("estatisticas",stats),("capital",pd.DataFrame(capital)),
                      ("progressivo",selected),("cobertura",pd.DataFrame(audit)),("resumo",summary)):
        data.to_csv(out/(name+".csv"),sep=";",decimal=",",index=False,encoding="utf-8-sig")
    report(out,events,summary,selected,test,fee)
    print(len(df),"cenários |",len(log),"registros nos testes |",summary.aprovado.sum(),"aprovados")


def report(out,events,summary,selected,test,fee):
    html = Path(__file__).with_suffix(".html").read_text()
    html += "<p>Agenda USD "+("disponível" if events is not None else "incompleta · variantes com notícias omitidas")
    html += f" · Comissão USD {fee:.2f} por lote, ida e volta · {summary.aprovado.sum()} configurações aprovadas.</p>"
    for model in ("MT5","Cent hipotética"):
        html += "<h2>"+model+"</h2>"
        for title,data,cols in [
            ("Seleção progressiva",selected,["ano","banca","risco_pct","spread","perfil","pior","saldo","retorno","queda","operacoes"]),
            ("Comparação dos dois anos",summary,KEY+["pior_retorno","maior_queda","min_operacoes","aprovado"]),
            ("Testes anuais e Monte Carlo",test,["ano","perfil","banca","risco_pct","spread","saldo","retorno","queda","selic","operacoes","recusas","perda_pct","metade_pct","p05"])]:
            table = data[data.modelo==model].reindex(columns=cols).drop(columns=["modelo"],errors="ignore")
            html += "<h3>"+title+"</h3><div>"+table.to_html(index=False,border=0,na_rep="—",
                float_format="%.2f",decimal=",").replace("False","Não").replace("True","Sim")+"</div>"
    (out/"painel.html").write_text(html+"</main></html>")


if __name__=="__main__":
    p=argparse.ArgumentParser()
    p.add_argument("src",type=Path)
    p.add_argument("out",type=Path)
    p.add_argument("--fee",type=float,default=0.)
    p.add_argument("--zone",default="Europe/Athens")
    p.add_argument("--cache",type=Path)
    run(**vars(p.parse_args()))
