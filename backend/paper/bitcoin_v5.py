"""BTCUSD demo exports. Closed-bar research, no terminal access."""
import argparse
import math
from pathlib import Path

import numpy as np
import pandas as pd
from numba import njit

from paper.markets import START, END, FUTURE, FX, benchmark, get_rates, coverage
from trading.didi_strategy import _build_indicator_frame

FRAMES = {5:"M5",15:"M15",30:"M30",60:"H1",240:"H4"}
MAS = ((3,8,20),(4,9,18),(5,13,34))
MODES = ("Fixa","Inversão","Progressiva + inversão")
REFERENCE = ("M15","3/8/20",2.,2.,MODES[2])
KEY = ["tempo","medias","atr","alvo","saida"]
ACCOUNT = ["banca","risco_pct"]
REASONS = ["tempo","stop","alvo","inversão","lacuna","pernoite"]
STEP = pd.Timedelta(minutes=5)


def read(src):
    if (src/"done.txt").read_bytes().strip()!=b"1316651":
        raise ValueError("Exportação de outra conta")
    contracts = pd.read_csv(src/"contracts.csv",sep=";",encoding="cp1252")
    if len(contracts)!=1:
        raise ValueError("Use AutoxBitcoinV5 na demo")
    c = next(contracts.itertuples())
    values = [c.factor,c.tick,c.point,c.spread,c.minimum,c.maximum,c.step,c.buy,c.sell,c.reference]
    if (c.asset!="BTCUSD" or not str(c.symbol).upper().startswith("BTCUSD") or c.inverse
            or not np.isfinite(values).all() or min(values)<=0 or c.minimum>c.maximum
            or not 0<=c.stops<c.reference):
        raise ValueError("Contrato BTCUSD inválido")
    f = pd.read_csv(src/"BTCUSD.csv",sep=";").set_index("time").astype(float)
    f.index = pd.to_datetime(f.index,format="%Y.%m.%d %H:%M")
    if (len(f)!=c.rows or not len(f) or not f.index.is_monotonic_increasing or f.index.has_duplicates
            or (f.index.minute%5).any() or not np.isfinite(f.values).all() or (f.low<=0).any()
            or (f.high<f[["open","low","close"]].max(axis=1)).any()
            or (f.low>f[["open","high","close"]].min(axis=1)).any()
            or (f.spread<0).any() or (f.volume<0).any()):
        raise ValueError("Arquivo M5 inválido")
    return f,c


def candles(f,minutes):
    g = f.resample(f"{minutes}min",closed="left",label="right")
    b = g.agg(dict(open="first",high="max",low="min",close="last",volume="sum"))
    return b[g.size()==minutes//5].rename_axis("timestamp").reset_index()


def signals(b,ind,ma):
    # Equivalent to evaluate_entry defaults and evaluate_exit. Work on all rows at once.
    a,m,l = [b.close.rolling(k).mean() for k in ma]
    lines = pd.concat([a,m,l],axis=1)
    tight = ((lines.max(axis=1)-lines.min(axis=1))/b.close<=.0015).shift(1,fill_value=False)
    x,y = a/m-1,l/m-1
    buy = (tight&(a>m)&(m>l)) | ((x.shift()<=0)&(x>0)) | ((y.shift()>=0)&(y<0))
    sell = (tight&(a<m)&(m<l)) | ((x.shift()>=0)&(x<0)) | ((y.shift()<=0)&(y>0))
    def align(s):
        return pd.Series(s.to_numpy(),index=b.timestamp).reindex(ind.timestamp).to_numpy()
    up = ind.dmi_buy & align(buy)
    down = ind.dmi_sell & align(sell)
    adx,w = ind.ADX_14,ind.bb_width
    ready = ((adx>=23)&(adx.diff()>0)&(w>1.05*ind.bb_width_ma)&(w.diff()>0)
             &(np.arange(len(ind))>=7))
    kick = (adx.shift(2)>adx.shift(3))&(adx.shift(2)>adx.shift())
    weak = kick&(w.diff()<0)&(w<ind.bb_width_ma)
    st = ind.STOCHk_14_3_3-ind.STOCHd_14_3_3
    tr = ind.TRIX_9_4-ind.TRIXs_9_4
    return pd.DataFrame(dict(side=np.where(ready&up,1,np.where(ready&down,-1,0)),
        close_buy=(down|(weak&(st<0)&(tr<0))).to_numpy(),
        close_sell=(up|(weak&(st>0)&(tr>0))).to_numpy(),
        atr=ind.ATRr_14.to_numpy()),index=ind.timestamp)


def align_signals(f,table):
    # Timestamp denotes the first tradable M5 open following the completed signal.
    aligned = table.reindex(f.index).fillna(dict(side=0,atr=0))
    return np.column_stack((aligned.side,aligned.close_buy.eq(True),aligned.close_sell.eq(True),
                            aligned.atr)).astype(float)


def prices(f,c):
    width = (f.spread*c.point).shift()
    proxy = width.where(width>0).rolling(1440,min_periods=60).quantile(.95)
    width = width.where(width>0,proxy.fillna(c.spread).clip(lower=c.spread)).clip(lower=c.tick)
    return np.column_stack((f.open,f.high,f.low,f.close,width,f.index.dayofyear,
                            f.index.hour*60+f.index.minute)).astype(float)


@njit
def simulate(px,sig,entries,limit,contract,bank,rate,multiple,reward,mode,stress,fee,record):
    tick,minimum,step,maximum,unit,buy,sell,reference,minstop = contract
    slip = tick*(3 if stress else 1)
    mult = 1.5 if stress else 1.
    balance = peak = morning = float(bank)
    day = last = -1
    count = wins = refused = skipped = paused = nights = 0
    dd = 0.
    journal = np.empty((len(entries) if record else 0,9))
    for i in entries:
        if i<=last or px[i,6]>=1320:
            continue
        if day!=px[i,5]:
            day,morning = px[i,5],balance
        if balance<=0 or balance<=.98*morning:
            paused += 1
            continue
        s = sig[i,0]
        width = px[i,4]*mult
        dist = math.ceil(multiple*sig[i,3]/tick)*tick
        entry = px[i,0]+(width if s>0 else 0.)+s*slip
        stop = entry-s*dist
        goal = entry+s*math.floor(reward*dist/tick)*tick
        if dist<=0 or width>dist*.25 or dist-width-slip<minstop or min(stop,goal)<=slip:
            skipped += 1
            continue
        risk = (dist+slip)*unit+fee
        margin = (buy if s>0 else sell)*max(1.,entry/reference)
        cap = min(maximum,balance*rate/risk,balance/margin)
        if cap<minimum:
            refused += 1
            continue
        lots = minimum+math.floor((cap-minimum)/step)*step
        reason = 0
        for j in range(i,limit):
            add = px[j,4]*mult if s<0 else 0.
            op = px[j,0]+add
            bad = (px[j,2] if s>0 else px[j,1])+add
            good = (px[j,1] if s>0 else px[j,2])+add
            close = px[j,3]+add
            done = True
            if day!=px[j,5]:
                price,reason = op,5
                nights += 1
            elif s*(op-stop)<=0:
                price,reason = op,4
            elif s*(op-goal)>=0:
                price,reason = goal,2
            elif mode>0 and j>i and sig[j,1 if s>0 else 2]>0:
                price,reason = op,3
            elif s*(bad-stop)<=0:  # stop first in an ambiguous bar
                price,reason = stop,1
            elif s*(good-goal)>=0:
                price,reason = goal,2
            else:
                price = close
                done = j==limit-1 or px[j,6]>=1375 or j-i>=143
                if mode==2 and s*(close-entry)>=dist:
                    # Ratchet only after the close, for subsequent bars.
                    lock = math.floor((s*(close-entry)/dist-1)*2)*.5*dist
                    target = min(s*entry+lock,s*close-minstop)
                    stop = s*max(s*stop,math.floor(target/tick)*tick)
            pnl = lots*((s*(price-entry)-slip)*unit-fee)
            equity = balance+pnl
            peak = max(peak,equity)
            dd = max(dd,100*(1-equity/peak))
            if done:
                break
        balance += pnl
        last = j
        if record:
            journal[count,0]=i
            journal[count,1]=j
            journal[count,2]=s
            journal[count,3]=lots
            journal[count,4]=risk*lots
            journal[count,5]=pnl
            journal[count,6]=balance
            journal[count,7]=reason
            journal[count,8]=entry
        count += 1
        wins += int(pnl>0)
    return (balance,dd,count,wins,refused,skipped,paused,nights),journal[:count]


def choose(rows):
    grouped = rows.groupby(KEY+ACCOUNT).agg(pior=("retorno","min"),n=("operacoes","min"),
        dd=("queda","max"),noites=("pernoites","max"),custos=("spread","nunique"),
        ok=("cobertura","all")).reset_index()
    good = grouped.query("ok and custos==2 and n>=50 and dd<=10 and noites==0 and pior>0")
    return good.sort_values(["pior","dd"]+KEY,ascending=[False,True]+[True]*5).drop_duplicates(ACCOUNT)


def windows(f,now):
    yield "Treino",START,pd.Timestamp("2024-12-01")
    yield "Teste 1",pd.Timestamp("2024-12-01"),pd.Timestamp("2025-12-01")
    yield "Teste 2",pd.Timestamp("2025-12-01"),END
    cut = min(now.to_period("M").start_time,(f.index[-1]+STEP+pd.Timedelta(days=1)).to_period("M").start_time)
    if cut>FUTURE:
        yield "Futuro",FUTURE,cut


def previous_m15(src,symbol):
    """Use only a completed V4 export for this same login and broker symbol."""
    root = src.parent.parent/"AutoxV4"
    for done in sorted(root.glob("1316651_*/done.txt"),key=lambda p:p.stat().st_mtime,reverse=True):
        try:
            if done.read_bytes().strip()!=b"1316651":
                continue
            manifest = pd.read_csv(done.parent/"contracts.csv",sep=";",encoding="cp1252")
            row = manifest[(manifest.asset=="BTCUSD")&(manifest.symbol==symbol)]
            if len(row)!=1:
                continue
            f = pd.read_csv(done.parent/"BTCUSD.csv",sep=";").set_index("time")
            f.index = pd.to_datetime(f.index,format="%Y.%m.%d %H:%M")
            if (len(f)==row.iloc[0]["rows"] and not f.index.has_duplicates
                    and f.index.is_monotonic_increasing and (f.index.minute%15==0).all()):
                return f[["open","high","low","close","volume"]].astype(float)
        except (OSError,ValueError,KeyError):
            continue
    return None


def monthly_audit(f,ref,periods):
    """No interpolation. M15 can verify trading activity, never replace M5 prices."""
    rows = []
    gaps = []
    for label,lo,hi in periods:
        w = f.loc[lo:hi-STEP]
        edges = pd.DatetimeIndex([lo-STEP,*w.index,hi])
        for i in np.flatnonzero((edges[1:]-edges[:-1])>pd.Timedelta(days=6)):
            gaps.append(dict(periodo=label,de=edges[i]+STEP,ate=edges[i+1]-STEP))
        for month in pd.period_range(lo,hi-STEP,freq="M"):
            start,end = month.start_time,(month+1).start_time-STEP
            part = w.loc[start:end]
            n = len(part)
            check = "sem M15"
            other = ref.loc[start:end] if ref is not None else None
            if other is not None and len(other):
                agg = part.resample("15min").agg(dict(open="first",high="max",low="min",close="last",volume="sum")).dropna()
                same = (agg.index.equals(other.index) and np.allclose(
                    agg.to_numpy(),other.to_numpy(),rtol=0,atol=1e-7) and (other.volume>0).all())
                check = "confere" if same else "diverge"
            ok = n>=6000 or (n>=5400 and check=="confere")
            rows.append(dict(periodo=label,mes=str(month),barras=n,dias=part.index.normalize().nunique(),
                primeira=part.index.min(),ultima=part.index.max(),M15=check,aceito=ok))
    return pd.DataFrame(rows),pd.DataFrame(gaps,columns=["periodo","de","ate"])


def run(src,out,fee,cache):
    if not math.isfinite(fee) or fee<0:
        raise ValueError("Comissão inválida")
    f,c = read(src)
    periods = list(windows(f,pd.Timestamp.now()))
    months,gaps = monthly_audit(f,previous_m15(src,c.symbol),periods)
    months.to_csv(out/"meses.csv",sep=";",index=False,encoding="utf-8-sig")
    gaps.to_csv(out/"lacunas.csv",sep=";",index=False,encoding="utf-8-sig")
    print(c.symbol,len(f),"velas M5 de",f.index.min(),"até",f.index.max(),flush=True)
    short = months[months.barras<6000]
    if len(short):
        print(short[["mes","barras","dias","M15","aceito"]].to_string(index=False))
    if len(gaps):
        print("Intervalos sem dados acima de seis dias")
        print(gaps.to_string(index=False))
    rates = get_rates(out,cache if len(periods)==3 else None,periods[-1][2])
    contract = np.array([c.tick,c.minimum,c.step,c.maximum,c.factor*FX,c.buy*FX,c.sell*FX,c.reference,c.stops])
    px = prices(f,c)
    audit,rows,log = [],[],[]
    for label,lo,hi in periods:
        w = f.loc[(f.index>=lo)&(f.index<hi)]
        ok = coverage(f,lo,hi) and months.loc[months.periodo==label,"aceito"].all()
        audit.append(dict(periodo=label,inicio=lo,fim_exclusivo=hi,barras=len(w),cobertura=bool(ok),
            spread_ausente_pct=100*(w.spread==0).mean(),selic=benchmark(rates,lo,hi) if rates else None,
            simbolo=c.symbol,minimo=c.minimum,passo=c.step,comissao_usd_lote=fee))
    pd.DataFrame(audit).to_csv(out/"cobertura.csv",sep=";",decimal=",",index=False)
    if not all(a["cobertura"] for a in audit[:3]):
        print("Histórico M5 insuficiente. Simulação suspensa. Diagnóstico em",out,flush=True)
        return False
    for minutes,tf in FRAMES.items():
        print("Calculando",tf,flush=True)
        b = candles(f,minutes)
        ind = _build_indicator_frame(b)
        if ind is None or len(ind)<80:
            raise ValueError("Indicadores indisponíveis em "+tf)
        for ma in MAS:
            sig = align_signals(f,signals(b,ind,ma))
            for a in audit:
                lo,hi = f.index.searchsorted([a["inicio"],a["fim_exclusivo"]])
                entries = np.flatnonzero(sig[lo:hi,0])+lo
                for multiple in (1.5,2.):
                    for reward in (1.5,2.,3.):
                        for mode,exit_name in enumerate(MODES):
                            config = (tf,"/".join(map(str,ma)),multiple,reward,exit_name)
                            ref = config==REFERENCE
                            if a["periodo"]=="Futuro" and not ref:
                                continue
                            for bank in (100,200):
                                for rate in (.005,.01):
                                    for stress in (False,True):
                                        key = dict(zip(KEY,config),periodo=a["periodo"],banca=bank,
                                                   risco_pct=rate*100,spread=1.5 if stress else 1.)
                                        values,records = simulate(px,sig,entries,hi,contract,bank,rate,
                                            multiple,reward,mode,stress,fee*FX,ref)
                                        stats = dict(zip(["saldo","queda","operacoes","ganhos","recusas",
                                                          "custos_bloqueados","pausas","pernoites"],values))
                                        rows.append(dict(**key,**stats,retorno=100*(stats["saldo"]/bank-1),
                                                         referencia=ref,cobertura=a["cobertura"],selic=a["selic"]))
                                        for i,j,s,lots,risk,pnl,balance,reason,entry in records:
                                            log.append(dict(**key,entrada=f.index[int(i)],vela_saida=f.index[int(j)],
                                                lado=s,lotes=lots,preco=entry,risco_rs=risk,resultado=pnl,
                                                saldo=balance,motivo=REASONS[int(reason)]))
    df = pd.DataFrame(rows)
    picks = choose(df[df.periodo=="Treino"])
    tests = df[df.periodo.isin(["Teste 1","Teste 2"])].copy()
    tests["passou"] = (tests.cobertura & (tests.operacoes>=50)&(tests.queda<=10)&
                        (tests.pernoites==0)&(tests.retorno>pd.to_numeric(tests.selic)))
    summary = tests.groupby(KEY+ACCOUNT).agg(pior_retorno=("retorno","min"),queda_max=("queda","max"),
        min_operacoes=("operacoes","min"),criterios=("passou","all")).reset_index()
    summary = summary.merge(picks[KEY+ACCOUNT+["pior"]],how="left",on=KEY+ACCOUNT)
    summary["selecionada"] = summary.pior.notna()
    selected = tests.merge(picks[KEY+ACCOUNT+["pior"]],on=KEY+ACCOUNT)
    for name,data in (("cenarios",df),("resumo",summary),("selecao",selected),
                      ("diario_referencia",pd.DataFrame(log))):
        data.to_csv(out/(name+".csv"),sep=";",decimal=",",index=False,encoding="utf-8-sig")
    page = Path(__file__).with_suffix(".html").read_text()
    page += f"<p>Comissão por lote de ida e volta em USD {fee:.2f} · {len(picks)} de 4 perfis selecionados no treino · {sum(summary.selecionada & summary.criterios)} passaram nos dois testes.</p>"
    cols = ["periodo"]+ACCOUNT+["spread","saldo","retorno","queda","operacoes","recusas","selic","cobertura"]
    for title,data in [("Referência futura",df[df.periodo=="Futuro"][cols]),
                       ("Escolhas do treino nos dois testes",selected[KEY+cols]),
                       ("Referência histórica",df[df.referencia & (df.periodo!="Futuro")][cols]),
                       ("Comparação exploratória",summary.sort_values("pior_retorno",ascending=False).head(30))]:
        page += "<h2>"+title+"</h2>"
        page += ("<div>"+data.to_html(index=False,border=0,decimal=",",float_format="%.2f",na_rep="—")
                 .replace("False","Não").replace("True","Sim")+"</div>") if len(data) else "<p>"+(
                 "Pendente de mês completo a partir de janeiro de 2027." if "futura" in title else "Nenhum perfil elegível.")+"</p>"
    (out/"painel.html").write_text(page+"</main></html>")
    print(len(df),"simulações |",len(picks),"seleções no treino | futuro", "disponível" if len(periods)>3 else "pendente")


if __name__=="__main__":
    p=argparse.ArgumentParser()
    p.add_argument("src",type=Path)
    p.add_argument("out",type=Path)
    p.add_argument("--fee",type=float,default=0.)
    p.add_argument("--cache",type=Path)
    if run(**vars(p.parse_args())) is False:
        raise SystemExit(42)
