"""Offline BTC M5 lab. V5 entries and execution conventions, no orders."""
import argparse
import math
from pathlib import Path

from numba import njit
import numpy as np
import pandas as pd

from paper import bitcoin_v5 as v5
from trading.didi_strategy import _build_indicator_frame

# One change at a time, plus combined and directional checks.
TREND, VOL, STREAK, LOCK, LONG, SHORT, RAW = (1,2,4,8,16,32,64)
PROFILES = {"V5":0, "Tendência":TREND, "Volatilidade":VOL, "Após perdas":STREAK,
            "Proteger lucro":LOCK, "Combinada":TREND|VOL|STREAK|LOCK,
            "Só compras":LONG, "Só vendas":SHORT, "Sem proteções":RAW}
COSTS = ("Normal","Estresse","Estimado ×2","Limite adverso")
KEY = ["banca","perfil","custo"]


def context(f):
    # Efficiency over 48 closed M5 bars. ATR proxy relative to trailing volatility.
    p = f.close
    move = p.diff(48)
    eff = move / p.diff().abs().rolling(48).sum().replace(0,np.nan)
    tr = pd.concat([f.high-f.low,(f.high-p.shift()).abs(),(f.low-p.shift()).abs()],axis=1).max(axis=1)
    vol = tr.rolling(14).mean()/p
    ratio = vol/vol.shift().rolling(2016,min_periods=288).median().replace(0,np.nan)
    state = pd.DataFrame({"regime":np.select([eff>=.25,eff<=-.25],[1,-1],0),
                          "vol":ratio,"missing":f.spread<=0},index=f.index).shift()
    state["missing"] = state.missing.ne(False)
    return state.astype(float).to_numpy()


def compare(f,ref):
    fields = ["open","high","low","close","volume"]
    g = f.resample("15min")
    a = g.agg(dict(open="first",high="max",low="min",close="last",volume="sum")).dropna()
    if ref is None:
        return pd.DataFrame(columns=["time","campos"])
    b = ref.loc[v5.START:v5.END-v5.STEP,fields]
    a,b = a.align(b,join="outer",axis=0)
    diff = ~np.isclose(a.values,b.values,atol=1e-7,rtol=0)
    where = diff.any(axis=1)
    out = a.add_suffix("_M5").join(b.add_suffix("_M15")).loc[where]
    out["campos"] = [",".join(np.array(fields)[row]) for row in diff[where]]
    out.loc[out.open_M5.isna(),"campos"]="ausente M5"
    out.loc[out.open_M15.isna(),"campos"]="ausente M15"
    return out.rename_axis("time").reset_index()


@njit
def allowed(flags,side,trend,vol):
    if flags & LONG and side<0 or flags & SHORT and side>0:
        return False
    if flags & TREND and side!=trend:
        return False
    if flags & VOL and not (.6<=vol<=1.6):
        return False
    return True


@njit
def budget(flags,balance,bank,high,losses):
    amount = balance*.01
    if flags & STREAK and losses>=2:
        amount *= .5
    if flags & LOCK and high>bank:
        floor = bank+.5*(high-bank)
        amount = min(amount,max(0.,balance-floor))
    return amount


@njit
def simulate(px,sig,entries,state,contract,bank,flags,stress,fee,adverse=False):
    tick,minimum,step,maximum,unit,buy,sell,reference,minstop = contract
    limit = len(px)
    multiple,reward = 1.5,3.
    mode = 1 if flags & RAW else 2
    slip = tick*(3 if stress else 1)
    mult = 1.5 if stress else 1.
    balance = peak = morning = float(bank)
    day = last = -1
    count = wins = refused = skipped = paused = nights = 0
    dd = 0.
    high = balance
    losses = filtered = protected = reduced = 0
    journal = np.empty((len(entries),13))
    for i in entries:
        if i<=last or px[i,6]>=1320:
            continue
        if day!=px[i,5]:
            day,morning = px[i,5],balance
        if balance<=0 or (not (flags & RAW) and balance<=.98*morning):
            paused += 1
            continue
        s = sig[i,0]
        if not allowed(flags,s,state[i,0],state[i,1]):
            filtered += 1
            continue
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
        amount = budget(flags,balance,bank,high,losses)
        if amount<risk*minimum and balance*.01>=risk*minimum:
            protected += 1
            continue
        cap = min(maximum,amount/risk,balance/margin)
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
                price,reason = (bad if adverse else stop),1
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
        high = max(high,balance)
        if amount < (balance-pnl)*.01-1e-10:
            reduced += 1
        losses = losses+1 if pnl<0 else 0
        journal[count,0]=i
        journal[count,1]=j
        journal[count,2]=s
        journal[count,3]=lots
        journal[count,4]=risk*lots
        journal[count,5]=pnl
        journal[count,6]=balance
        journal[count,7]=reason
        journal[count,8]=entry
        journal[count,9]=amount
        journal[count,10]=state[i,0]
        journal[count,11]=state[i,1]
        journal[count,12]=state[i,2]
        count += 1
        wins += int(pnl>0)
    return (balance,dd,count,wins,refused,skipped,paused,nights,filtered,protected,reduced),journal[:count]


def ledger(raw,index,key):
    data = pd.DataFrame(raw,columns=["i","j","s","lotes","risco","resultado","saldo","motivo",
                                    "preco","orcamento","regime","vol_rel","estimado"])
    data["entrada"] = index.take(data.pop("i").astype(int))
    data["vela_saida"] = index.take(data.pop("j").astype(int))
    data["janela"] = np.select([data.entrada<pd.Timestamp("2024-12-01"),data.entrada<pd.Timestamp("2025-12-01")],
                               ["Treino","Teste 1"],"Teste 2")
    data["lado"] = data.pop("s").map({1:"Compra",-1:"Venda"})
    data["regime"] = data.regime.map({1:"Alta",-1:"Baixa",0:"Lateral"})
    data["motivo"] = data.motivo.map(dict(enumerate(v5.REASONS)))
    data["dia"] = data.entrada.dt.dayofweek.map(dict(enumerate("Seg Ter Qua Qui Sex Sáb Dom".split())))
    data["hora"] = data.entrada.dt.hour
    data["mes"] = data.vela_saida.dt.strftime("%Y-%m")
    data["R"] = data.resultado/data.risco
    data["ganhou"] = (data.resultado>0)*100.
    data["volatilidade"] = np.select([data.vol_rel<.6,data.vol_rel>1.6,data.vol_rel.isna()],
                                        ["Baixa","Alta","Sem base"],"Normal")
    return data.assign(**key)


def aggregate(j,fields):
    return j.groupby(KEY+fields).agg(operacoes=("R","size"),resultado=("resultado","sum"),
        acerto_pct=("ganhou","mean"),media_R=("R","mean"),pior_R=("R","min")).reset_index()


def monthly(j,summary):
    months = pd.period_range(v5.START,v5.END-v5.STEP,freq="M").astype(str)
    data = summary[KEY].merge(pd.DataFrame({"mes":months}),how="cross")
    sums = j.groupby(KEY+["mes"]).resultado.agg(["sum","size"]).reset_index()
    data = data.merge(sums,how="left",on=KEY+["mes"]).fillna(0)
    data["saldo"] = data.banca+data.groupby(KEY,sort=False)["sum"].cumsum()
    return data.rename(columns={"sum":"resultado","size":"operacoes"})


def run(src,out,fee):
    if not math.isfinite(fee) or fee<0:
        raise ValueError("Comissão inválida")
    all_bars,c = v5.read(src)
    f = all_bars.loc[v5.START:v5.END-v5.STEP]
    ref = v5.previous_m15(src,c.symbol)
    periods = list(v5.windows(f,v5.END))[:3]
    months,gaps = v5.monthly_audit(f,ref,periods)
    diffs = compare(f,ref)
    def save(name,df):
        df.to_csv(out/(name+".csv"),index=False,sep=";",decimal=",",encoding="utf-8-sig")
    months["divergencias"] = (months.mes.map(diffs.time.dt.strftime("%Y-%m").value_counts()).fillna(0)
                               if ref is not None else np.nan)
    months["spread_ausente_pct"] = months.mes.map((f.spread<=0).groupby(f.index.to_period("M").astype(str)).mean()*100)
    save("auditoria",months)
    save("divergencias",diffs)
    save("lacunas",gaps)
    if not months.aceito.all() or not gaps.empty or not all(v5.coverage(f,a,b) for _,a,b in periods):
        raise SystemExit("M5 incompleto. Confira auditoria.csv em "+str(out))
    print("BTCUSD M5",len(f),"velas. Calculando DiDi 4/9/18...",flush=True)
    bars = v5.candles(f,5)
    ind = _build_indicator_frame(bars)
    if ind is None or len(ind)<80:
        raise ValueError("Indicadores indisponíveis")
    sig = v5.align_signals(f,v5.signals(bars,ind,(4,9,18)))
    entries = np.flatnonzero(sig[:,0])
    px = v5.prices(f,c)
    state = context(f)
    contract = np.array([c.tick,c.minimum,c.step,c.maximum,c.factor*v5.FX,c.buy*v5.FX,c.sell*v5.FX,c.reference,c.stops])
    rows,logs = [],[]
    for cost in COSTS:
        print(cost,flush=True)
        data = px.copy()
        if cost==COSTS[2]:
            data[state[:,2]==1,4]*=2
        for bank in (100,200):
            for name,flags in PROFILES.items():
                key = dict(banca=bank,perfil=name,custo=cost)
                values,raw = simulate(data,sig,entries,state,contract,bank,flags,cost==COSTS[1],fee*v5.FX,cost==COSTS[3])
                stats = dict(zip(["saldo","queda","operacoes","ganhos","recusas","custos_bloqueados",
                                   "pausas","pernoites","filtrados","bloqueios_protecao","risco_reduzido"],values))
                rows.append(dict(**key,**stats,retorno=100*(stats["saldo"]/bank-1)))
                logs.append(ledger(raw,f.index,key))
    j = pd.concat(logs,ignore_index=True)
    summary = pd.DataFrame(rows)
    base = summary.loc[summary.perfil=="V5",["banca","custo","saldo","queda"]]
    summary = summary.merge(base,on=["banca","custo"],suffixes=("","_V5"))
    summary["diferenca_rs"] = summary.saldo-summary.saldo_V5
    summary["reducao_queda_pp"] = summary.queda_V5-summary.queda
    monthly_data = monthly(j,summary)
    check = monthly_data.groupby(KEY).agg(final=("saldo","last"),n=("operacoes","sum")).reset_index().merge(summary,on=KEY)
    if not np.allclose(check.final,check.saldo,atol=.00001,rtol=0) or not (check.n==check.operacoes).all():
        raise RuntimeError("Falha na conciliação do diário")
    save("cenarios",summary)
    save("mensal",monthly_data)
    save("diario",j)
    for group in ["regime","volatilidade","lado","dia","hora","estimado"]:
        save(group,aggregate(j,[group]))
    save("janela_regime",aggregate(j,["janela","regime","lado"]))
    save("janela_spread",aggregate(j,["janela","estimado"]))
    save("dia_hora",aggregate(j,["dia","hora"]))
    save("regime_lado",aggregate(j,["regime","lado"]))
    save("contrato",pd.DataFrame([dict(simbolo=c.symbol,minimo=c.minimum,passo=c.step,
        spread_referencia=c.spread,comissao_usd_lote=fee,cambio=v5.FX)]))
    report(out,summary,j,months,fee)
    print(len(summary),"cenários conciliados |",len(j),"registros")


def report(out,summary,j,months,fee):
    text = Path(__file__).with_suffix(".html").read_text()
    text += f"<p>Comissão USD {fee:.2f} por lote, ida e volta. As diferenças usam a V5 da mesma banca e custo.</p>"
    def table(df):
        return "<div>"+df.to_html(index=False,decimal=",",float_format="%.2f",border=0,na_rep="—")+"</div>"
    for bank in (100,200):
        sub = summary[summary.banca==bank]
        text += f"<h2>Banca de R$ {bank}</h2>"
        for cost in COSTS:
            text += "<h3>"+cost+"</h3>"+table(sub[sub.custo==cost][["perfil","saldo","retorno","queda",
                 "diferenca_rs","reducao_queda_pp","operacoes","recusas","bloqueios_protecao","pernoites"]])
        base = j[(j.banca==bank)&(j.custo=="Normal")&(j.perfil=="V5")]
        text += "<h3>V5 por direção e regime · custos normais</h3>"+table(aggregate(base,["regime","lado"]).drop(columns=KEY))
    text += "<h2>Auditoria dos 60 meses</h2>"+table(months[["mes","barras","M15","divergencias","spread_ausente_pct"]])
    (out/"painel.html").write_text(text+"</main></html>")


if __name__=="__main__":
    parser=argparse.ArgumentParser()
    parser.add_argument("src",type=Path)
    parser.add_argument("out",type=Path)
    parser.add_argument("--fee",type=float,default=0.)
    run(**vars(parser.parse_args()))
