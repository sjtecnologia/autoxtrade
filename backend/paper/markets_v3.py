"""M30 demo exports only. One position across markets, no trading interface."""
import argparse
import math
from dataclasses import dataclass
from pathlib import Path

import numpy as np
import pandas as pd

from paper.markets import Market, FX, PERIODS, FUTURE, load, coverage, get_rates, benchmark

ASSETS = ("BTCUSD", "NAS100", "SP500", "DJ30")
PROFILES = ("Base", "Gestão", "Gestão + horários")
COSTS = ((1., 1), (1.5, 3))


@dataclass
class Trade:
    asset: str
    start: pd.Timestamp
    end: pd.Timestamp
    side: int
    risk: float
    margin: float
    marks: list  # (pnl per lot with partial, pnl per lot without partial)
    reason: str
    partial: bool
    contract: object


def signals(m, f):
    p = f.close
    efficiency = p.diff(20).abs() / p.diff().abs().rolling(20).sum().replace(0, np.nan)
    trend = efficiency.shift() >= .35
    flat = efficiency.shift() <= .20
    # Market.rules already delays decisions by one bar.
    momentum = "Rompimento" if m.c.asset == "BTCUSD" else "Nova York"
    return m.rules[momentum].where(trend, m.rules["Retorno à média"].where(flat, 0))


def path(m, i, side, end, cost, fee, managed):
    c = m.c
    mult, ticks = cost
    slip = ticks*c.tick
    width = mult*m.spread[i]
    if not np.isfinite(m.atr[i]) or m.atr[i] <= 0:
        return
    dist = math.ceil(2*m.atr[i]/c.tick)*c.tick
    if width > .25*dist or dist-width-slip < c.stops:
        return
    entry = m.o[i] + (width if side > 0 else 0) + side*slip
    stop = entry-side*dist
    target = entry+side*2*dist
    if min(target, stop) <= slip:
        return
    unit = FX*c.factor
    risk = (dist+slip)*unit + fee*FX
    margin = (c.buy if side > 0 else c.sell)*FX*max(1., entry/c.reference)
    marks, part = [], None
    for j in range(i, min(end, i+12)):
        add = mult*m.spread[j] if side < 0 else 0
        op = m.o[j]+add
        bad = (m.l[j] if side > 0 else m.h[j])+add
        good = (m.h[j] if side > 0 else m.l[j])+add
        close = m.close[j]+add
        # Stop wins ambiguous bars. A raised stop applies only from the next bar.
        if side*(op-stop) <= 0:
            px, reason = op, "gap"
        elif m.time[j].date() != m.time[i].date():
            px, reason = op, "pernoite"
        elif side*(op-target) >= 0:
            px, reason = target, "alvo"
        elif side*(bad-stop) <= 0:
            px, reason = stop, "stop"
        else:
            if managed and part is None and side*(good-entry) >= dist:
                part = (dist-slip)*unit-fee*FX
            if side*(good-target) >= 0:
                px, reason = target, "alvo"
            else:
                px = close
                reason = "tempo" if j == end-1 or j == i+11 or m.time[j].hour >= 20 else ""
                if part is not None and np.isfinite(m.atr[j]):
                    # Signed price coordinates work for both buys and sells.
                    candidate = min(side*close-c.stops,
                                    max(side*entry, side*close-1.5*m.atr[j]))
                    stop = side*max(side*stop, math.floor(candidate/c.tick)*c.tick)
        full = (side*(px-entry)-slip)*unit-fee*FX
        marks.append((full if part is None else (part+full)/2, full))
        if reason:
            break
    return Trade(c.asset, m.time[i], m.time[j], side, risk, margin, marks,
                 reason, part is not None, c)


def size(t, balance, rate, divisor):
    c = t.contract
    minimum, step = c.minimum/divisor, c.step/divisor
    cap = min(c.maximum, balance*rate/t.risk, balance/t.margin)
    if cap < minimum:
        return 0., False
    lots = minimum + math.floor((cap-minimum)/step)*step
    half = (lots/2-minimum)/step
    return lots, half >= -1e-9 and abs(half-round(half)) < 1e-8


def train(trades):
    groups = {}
    for t in trades:
        if t.start < PERIODS[1][1] or t.end >= PERIODS[1][2]:
            continue
        groups.setdefault((t.asset, t.start.hour), []).append(t.marks[-1][1]/t.risk)
    return {k: (len(v), float(np.mean(v)), len(v)>=30 and sum(v)<0)
            for k, v in groups.items()}


def replay(seq, bank, rate, divisor, blocked, journal, key):
    balance = peak = float(bank)
    dd = count = wins = conflicts = refused = paused = filtered = partial = nights = 0
    last = day = None
    for t in seq:
        if (t.asset, t.start.hour) in blocked:
            filtered += 1
            continue
        if last is not None and t.start <= last:
            conflicts += 1
            continue
        if t.start.date() != day:
            day, morning, daily_peak = t.start.date(), balance, balance
        if balance <= 0 or balance <= morning*.98 or (daily_peak>=morning*1.02 and balance<=morning+(daily_peak-morning)/2):
            paused += 1
            continue
        lots, split = size(t, balance, rate, divisor)
        if not lots:
            refused += 1
            continue
        for mark in t.marks:
            pnl = lots*mark[0 if split else 1]
            equity = balance+pnl
            peak = max(peak, equity)
            dd = max(dd, 100*(1-equity/peak))
        balance += pnl
        daily_peak = max(daily_peak, balance)
        last = t.end
        count += 1
        wins += int(pnl>0)
        nights += int(t.start.date()!=last.date())
        partial += int(split and t.partial)
        journal.append(dict(**key, ativo=t.asset, entrada=t.start, saida=last, lado=t.side,
                            lotes=lots, risco_rs=t.risk*lots, parcial=split and t.partial,
                            motivo=t.reason, resultado=pnl, saldo=balance))
    return dict(**key, saldo=balance, retorno=100*(balance/bank-1), queda=dd,
                operacoes=count, ganhos=wins, recusas=refused, conflitos=conflicts,
                pausas=paused, filtrados=filtered, parciais=partial, pernoites=nights)


def batch(root):
    for p in sorted(root.glob("1316651_*/done.txt"), key=lambda p:p.stat().st_mtime, reverse=True):
        manifest = p.parent/"contracts.csv"
        if (p.read_bytes().strip()==b"1316651" and manifest.is_file()
                and b"margin_probe" in manifest.read_bytes().split(b"\n",1)[0]):
            return p.parent
    raise ValueError("Exporte a demo 1316651 com AutoxMultiMercado 2.00.")


def run(root, out, zone, fee, cache=None):
    if not math.isfinite(fee) or fee<0:
        raise ValueError("Comissão inválida")
    src = batch(root)
    print("Exportação", src, flush=True)
    contracts = pd.read_csv(src/"contracts.csv", sep=";", encoding="cp1252")
    selected = contracts[contracts.asset.isin(ASSETS)]
    if set(selected.asset)!=set(ASSETS) or len(selected)!=4 or selected.symbol.duplicated().any():
        raise ValueError("Verifique os quatro contratos BTCUSD, NAS100, SP500 e DJ30.")
    markets, audit = {}, []
    for c in selected.itertuples():
        if c.inverse:
            raise ValueError("Contrato inverso incompatível")
        f = load(src,c)
        m = Market(f,c,zone)
        # Conservative missing-spread proxy. Only past observations enter the percentile.
        proxy = (f.spread*c.point).where(f.spread>0).shift().rolling(480,min_periods=20).quantile(.9)
        missing = f.spread.shift().fillna(0)<=0
        m.spread = m.spread.copy()
        m.spread[missing] = proxy[missing].fillna(c.spread).clip(lower=max(c.tick,c.spread))
        s = signals(m,f)
        markets[c.asset] = (m, f, [(i,int(s.iloc[i])) for i in np.flatnonzero(s)])
        audit.append(dict(ativo=c.asset, simbolo=c.symbol, minimo=c.minimum, passo=c.step,
                          sem_spread_pct=100*missing.mean(), inicio=f.index.min(), fim=f.index.max()))
    periods = [PERIODS[1], PERIODS[2]]
    cut = pd.Timestamp.now(tz=zone).tz_localize(None).normalize().replace(day=1)
    if cut>FUTURE and all(f.index[-1]>=FUTURE for _,f,_ in markets.values()):
        periods.append(("Futuro", FUTURE, cut))
        cache = None
    rates = get_rates(out,cache,periods[-1][2])
    results, journal, hours = [], [], {}
    for label, lo, hi in periods:
        print(label, lo.date(), hi.date(), flush=True)
        ok = all(coverage(f,lo,hi) for _,f,_ in markets.values())
        selic = benchmark(rates,lo,hi) if rates else None
        for cost in COSTS:
            for managed in (False,True):
                seq = []
                for m,f,entries in markets.values():
                    end = f.index.searchsorted(hi)
                    for i,side in entries:
                        if lo<=m.time[i]<hi:
                            t = path(m,i,side,end,cost,fee,managed)
                            if t:
                                seq.append(t)
                seq.sort(key=lambda t:(t.start,t.asset))
                if label=="Desenvolvimento" and managed and cost==COSTS[0]:
                    hours = train(seq)
                for profile in (PROFILES[1:] if managed else PROFILES[:1]):
                    if profile==PROFILES[2] and label=="Desenvolvimento":
                        continue
                    blocked = {k for k,v in hours.items() if v[2]} if profile==PROFILES[2] else set()
                    for bank in (100,200):
                        for rate in (.0025,.005,.01):
                            for model,div in (("MT5",1),("Cent hipotética",100)):
                                key = dict(periodo=label, perfil=profile, banca=bank, modelo=model,
                                           risco_pct=100*rate, spread=cost[0], ticks=cost[1])
                                row = replay(seq,bank,rate,div,blocked,journal,key)
                                results.append(dict(**row,cobertura=ok,selic=selic,comissao_usd_lote=fee))
    df = pd.DataFrame(results)
    df["criterios"] = (df.cobertura & (df.operacoes>=50) & (df.queda<=10) &
                       (df.pernoites==0) & (df.retorno>pd.to_numeric(df.selic)))
    keys = ["perfil","banca","modelo","risco_pct"]
    df["ambos_custos"] = df.groupby(keys+["periodo"]).criterios.transform("all")
    h = pd.DataFrame([(*k,*v) for k,v in sorted(hours.items())],
                     columns=["ativo","hora","amostra","media_R","bloqueado"])
    for name,data in (("cenarios",df),("diario",pd.DataFrame(journal)),
                      ("horarios",h),("cobertura",pd.DataFrame(audit))):
        data.to_csv(out/(name+".csv"),sep=";",decimal=",",index=False,encoding="utf-8-sig")
    html = Path(__file__).with_suffix(".html").read_text()
    for label,_,_ in reversed(periods):
        rows = df[(df.periodo==label)&(df.modelo=="MT5")].copy()
        cols = ["perfil","banca","risco_pct","spread","operacoes","recusas","parciais",
                "saldo","retorno","queda","selic","ambos_custos"]
        html += f"<h2>{label}</h2><div>"+rows.sort_values(keys+["spread"])[cols].to_html(
            index=False, border=0, decimal=",", float_format="%.2f",na_rep="—").replace(
                "False","Não").replace("True","Sim")+"</div>"
    (out/"painel.html").write_text(html+"</main></html>")
    print(len(df),"cenários. Futuro", "disponível" if len(periods)>2 else "pendente")


if __name__=="__main__":
    p=argparse.ArgumentParser()
    p.add_argument("root",type=Path)
    p.add_argument("out",type=Path)
    p.add_argument("--zone",default="Europe/Athens")
    p.add_argument("--fee",type=float,default=0.)
    p.add_argument("--cache",type=Path)
    run(**vars(p.parse_args()))
