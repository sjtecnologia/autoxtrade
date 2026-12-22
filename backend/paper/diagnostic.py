"""Post-trade audit for MultiStrategy. Only archived data is read."""
import argparse
from collections import defaultdict
import hashlib
import json
from pathlib import Path

import numpy as np
import pandas as pd

from paper.multi import START, END, NAMES, USD_PAIRS, indicators, proposals, specs
from paper.eurusd_lab import load_m5
from paper.pacific import Quotes, prepare, trade, simulate

PIP = .0001
SLIP = .00001
FX = 5.
DAYS = ["Seg","Ter","Qua","Qui","Sex","Sáb","Dom"]


def width(hour,floor,extra):
    return (np.maximum(np.where((hour==0)|(hour==23),3.,np.where((hour>=7)&(hour<20),1.3,1.8)),floor)+extra)*PIP


def audit(source):
    def read(name):
        return pd.read_csv(source/(name+".csv"),sep=";",decimal=",")
    results = read("resultados")
    cases = results[results.etapa!="Anual"].set_index("id",verify_integrity=True)
    contracts = specs(source/"contratos.csv")
    log = read("diario").join(cases[["banca","risco","minimo","etapa","periodo","extra"]],on="id",validate="m:1")
    if log.banca.isna().any():
        raise ValueError("Há operações sem cenário")
    for col in ("entrada","saida"):
        log[col] = pd.to_datetime(log[col])
    if not (log.saida>=log.entrada).all() or not log.lado.isin([-1,1]).all() or (log.unidades<=0).any():
        raise ValueError("Data, lado ou volume inválido no diário")
    groups = log.groupby("id")
    if (log.entrada<=groups.saida.shift()).any():
        raise ValueError("Operações sobrepostas")
    counts = groups.size().reindex(cases.index,fill_value=0)
    totals = groups.resultado.sum().reindex(cases.index,fill_value=0)
    if not (counts==cases.operacoes).all() or not np.allclose(cases.banca+totals,cases.saldo,rtol=0,atol=.0001):
        raise ValueError("Resumo e diário divergentes")
    if not np.allclose(log.banca+groups.resultado.cumsum(),log.saldo,rtol=0,atol=.0001):
        raise ValueError("Saldo intermediário divergente")
    # Attribute the side of the spread paid relative to the bid at the same fills.
    charged = log.entrada.where(log.lado==1,log.saida)
    floor = log.par.map({p:c["spread_pips"] for p,c in contracts.items()})
    log["spread_rs"] = width(charged.dt.hour,floor,log.extra)*log.unidades*FX
    log["deslizamento_rs"] = 2*SLIP*FX*log.unidades
    calendar = pd.date_range(log.entrada.min().normalize(),log.saida.max().normalize())
    weights = pd.Series(np.array([1,1,3,1,1,0,0])[calendar.weekday],index=calendar)
    cumulative = weights.cumsum()-weights
    nights = log.saida.dt.normalize().map(cumulative)-log.entrada.dt.normalize().map(cumulative)
    pts = np.where(log.lado==1,log.par.map({p:c["compra"] for p,c in contracts.items()}),
                   log.par.map({p:c["venda"] for p,c in contracts.items()}))
    log["swap_rs"] = nights*pts*.00001*log.unidades*FX
    log["custo_rs"] = log.spread_rs+log.deslizamento_rs-log.swap_rs
    log["bruto_bid"] = log.resultado+log.custo_rs
    log["dia"] = log.entrada.dt.weekday.map(dict(enumerate(DAYS)))
    log["hora_servidor"] = log.entrada.dt.hour
    log["direcao"] = log.lado.map({1:"Compra",-1:"Venda"})
    return results,log,contracts,read("cobertura")


def breakdown(log):
    metrics = dict(operacoes=("resultado","size"),ganhos=("resultado",lambda r:(r>0).sum()),
                   bruto=("bruto_bid","sum"),spread=("spread_rs","sum"),
                   deslizamento=("deslizamento_rs","sum"),swap=("swap_rs","sum"),
                   liquido=("resultado","sum"))
    parts = []
    for col in ("par","dia","hora_servidor","direcao","regime","motivo"):
        table = log.groupby(["id",col]).agg(**metrics).reset_index().rename(columns={col:"valor"})
        parts.append(table.assign(dimensão=col))
    return pd.concat(parts,ignore_index=True)


def examine(q,r):
    """Independent OHLC checks. Only prices known before or at the fill count."""
    i,j = q.time.searchsorted([r.entrada,r.saida])
    if j>=len(q.time) or q.time[i]!=r.entrada or q.time[j]!=r.saida:
        raise ValueError(f"Vela ausente em {r.par} {r.entrada} / {r.saida}")
    side = r.lado
    size = r.unidades*FX
    distance = r.risco_rs/size-SLIP
    if distance<=0:
        raise ValueError("Risco inválido")
    slop = 5.1e-9/size+1e-12
    spread = q.width[i:j+1]+r.extra*PIP
    entry = q.o[i]+side*SLIP+(spread[0] if side>0 else 0.)
    stop,goal = entry-side*distance,entry+side*3*distance
    price = q.o[j]+(spread[-1] if side<0 else 0.)
    reason = None
    deadline = r.entrada.normalize()+pd.Timedelta(days=4-r.entrada.weekday(),hours=20)
    if side>0:
        best,worst = q.h[i:j+1]-entry,q.l[i:j+1]-entry
    else:
        best,worst = entry-q.l[i:j+1]-spread,entry-q.h[i:j+1]-spread
    early = bool((best[:-1]>=3*(distance+slop)).any() or (worst[:-1]<=-distance-slop).any()
                 or (j>i and q.time[j-1]>=deadline))
    opening = side*(price-entry)
    ambiguous = False
    if opening<=-distance+slop:
        reason = "stop"
    elif opening>=3*(distance-slop):
        reason,price = "alvo",goal
    elif r.saida>=deadline:
        reason = "sexta"
    elif worst[-1]<=-distance+slop:
        ambiguous = bool(best[-1]>=3*(distance-slop))
        reason,price = "stop",stop
    elif best[-1]>=3*(distance-slop):
        reason,price = "alvo",goal
    elif j==len(q.time)-1 or (r.etapa=="Progressivo" and
                               q.time[j+1]>=pd.Timestamp(int(r.periodo[-4:]),12,1)):
        reason,price = "fim",q.close[j]+(spread[-1] if side<0 else 0.)
    # At an intrabar exit the order of the other extreme is unknown.
    move = side*(price-entry)
    hi = max(0,opening,move,best[:-1].max(initial=0))
    lo = min(0,opening,move,worst[:-1].min(initial=0))
    if reason=="fim":
        hi,lo = max(hi,best[-1]),min(lo,worst[-1])
    pnl = (move-SLIP)*size+r.swap_rs
    end = q.time.searchsorted(r.saida+pd.Timedelta(hours=24),side="right")
    recovery = None
    if reason=="stop" and end>j+1:
        later = q.h[j+1:end] if side>0 else q.l[j+1:end]+q.width[j+1:end]+r.extra*PIP
        recovery = bool((side*(later-entry)>=distance).any())
    return dict(preco_entrada=entry,stop=stop,alvo=goal,preco_saida=price-side*SLIP,
                mfe_r=hi/distance,mae_r=-lo/distance,ambigua=ambiguous,
                voltou_1r_24h=recovery,erro_rs=pnl-r.resultado,
                confere=bool(not early and reason==r.motivo and abs(pnl-r.resultado)<.00001),
                motivo_recalculado=reason or "sem gatilho")


def excursions(q,log):
    unique = log.drop_duplicates(["entrada","saida","lado","extra","risco_rs","unidades","motivo","etapa","periodo"])
    keys = ["entrada","saida","lado","extra","risco_rs","unidades","motivo","etapa","periodo"]
    audit_rows = pd.DataFrame([examine(q,t) for t in unique.itertuples()],index=unique.index)
    return log.merge(unique[keys].join(audit_rows),on=keys,validate="m:1")


def potential(m,q):
    atr = m.ATRr_14
    ok = (atr>0)&(atr<=2*atr.shift().rolling(48).median())&(m.index.weekday<5)
    ok &= ~((m.index.weekday==4)&(m.index.hour>=20))
    slots = defaultdict(list)
    for t,a in atr[ok].items():
        if t in q.time:
            slots[t.year,t.hour,t.minute].append((t,a))
    return slots


def sample(items,slots,rng):
    # Matched by pair, calendar year and server clock. Unique dates per stratum.
    by_time = defaultdict(list)
    for t,side,_,_,meta in items:
        by_time[t.year,t.hour,t.minute].append((side,meta))
    out = []
    for key,group in by_time.items():
        pool = slots[key]
        for idx,(side,meta) in zip(rng.choice(len(pool),len(group),replace=False),group):
            t,atr = pool[idx]
            out.append((t,side,0.,atr,meta))
    return out


def prefix_check(f,zone,full):
    rows = []
    for fraction in (.36,.73):
        cut = int(len(f)*fraction)
        last = f.index[cut-1]+pd.Timedelta(minutes=5)
        a = sorted((t,s,meta) for t,s,_,_,meta in full if t<=last)
        b = sorted((t,s,meta) for t,s,_,_,meta in proposals(indicators(f.iloc[:cut],30),zone))
        rows.append(dict(corte=last,completo=len(a),prefixo=len(b),igual=a==b))
    return rows


def controls(markets,items,slots,contracts,results,n):
    rng = np.random.default_rng(1316651)
    cases = results[(results.etapa=="Contínuo") & (results.extra==0)]
    rows = []
    for name in NAMES:
        print("Controles",name,flush=True)
        original = {p:[item for item in seq if item[-1][0]==name] for p,seq in items.items()}
        plans = [("Original",3),("Sem custos",3),("Invertido",3)]
        plans += [("Alvo",x) for x in (1,1.5,2,2.5,4)]
        plans += [(f"Sorteio {i+1}",3) for i in range(n)]
        for test,ratio in plans:
            paths = []
            for pair,q in markets.items():
                seq = original[pair]
                if test=="Invertido":
                    seq = [(t,-s,0.,atr,meta) for t,s,_,atr,meta in seq]
                elif test.startswith("Sorteio"):
                    seq = sample(seq,slots[pair],rng)
                for item in prepare(q,seq):
                    p = trade(q,item,"ATR",ratio,0,len(q.time),friction=test!="Sem custos")
                    if p:
                        paths.append((pair,p))
            paths.sort(key=lambda pair:(pair[1][0],pair[0]))
            times = [p[1][0] for p in paths]
            for case in cases[cases.estrategia==name].itertuples():
                step = 0 if case.minimo=="MT5" else int(case.minimo)
                stats = simulate(paths,times,contracts,case.banca,case.risco/100,step,True)
                matches = None
                if test=="Original":
                    matches = (abs(case.saldo-stats["saldo"])<.0001 and
                               case.operacoes==stats["operacoes"] and
                               abs(case.queda_m5-stats["queda_m5"])<.0001)
                rows.append(dict(id=case.id,teste=test,alvo=ratio,reproduz=matches,**stats))
    return pd.DataFrame(rows)


def write_table(df,path):
    df.to_csv(path,index=False,encoding="utf-8-sig",sep=";",decimal=",",float_format="%.9f")


def run(source,root,out,n):
    results,log,contracts,coverage = audit(source)
    out.mkdir(parents=True,exist_ok=True)
    zone = coverage.fuso.unique()
    if len(zone)!=1:
        raise ValueError("Fusos divergentes")
    markets,items,slots,checks = {},{},{},[]
    details = []
    for pair in USD_PAIRS:
        print("Conferindo",pair,flush=True)
        f = load_m5(root/pair/f"{pair}_M5_5anos.txt",pair,completed_year=True)
        f = f[(f.index>=START)&(f.index<END)]
        if len(f)!=coverage.set_index("par").loc[pair,"velas"]:
            raise ValueError("Quantidade de velas diferente da rodada MultiStrategy em "+pair)
        m = indicators(f,30)
        markets[pair] = Quotes(f,contracts[pair])
        slots[pair] = potential(m,markets[pair])
        full = list(proposals(m,zone[0]))
        items[pair] = [x for x in full if x[0] in markets[pair].time]
        checks.extend(dict(par=pair,**x) for x in prefix_check(f,zone[0],full))
        rows = log[log.par==pair]
        if len(rows):
            part = excursions(markets[pair],rows)
            signal_map = {(t,meta[0]):(s,a) for t,s,_,a,meta in items[pair]}
            part["sinal_ok"] = [((z:=signal_map.get((r.entrada,r.estrategia))) is not None and
                                  z[0]==r.lado and abs((2*z[1]+SLIP)*r.unidades*FX-r.risco_rs)<.00001)
                                 for r in part.itertuples()]
            details.append(part)
    detail = pd.concat(details,ignore_index=True).sort_values(["id","entrada"])
    write_table(detail,out/"operacoes.csv")
    write_table(pd.DataFrame(checks),out/"prefixos.csv")
    groups = breakdown(log)
    write_table(groups,out/"segmentos.csv")
    ctr = controls(markets,items,slots,contracts,results,n)
    write_table(ctr,out/"controles.csv")
    failed = detail[~detail.confere|~detail.sinal_ok]
    write_table(failed,out/"divergencias.csv")
    ok = failed.empty and all(x["igual"] for x in checks) and ctr[ctr.teste=="Original"].reproduz.all()
    print("Conferência interna:", "OK" if ok else "há divergências",flush=True)
    make_page(out,results,detail,groups,ctr,ok,zone[0])
    tester(out,detail)
    manifest = dict(fim_exclusivo=str(END),fuso=zone[0],semente=1316651,sorteios=n,
                    reserva_desde="2027-01-01",arquivos={})
    for f in [Path(__file__),Path(__file__).with_name("multi.py"),Path(__file__).with_name("pacific.py"),
              source/"diario.csv",source/"resultados.csv",source/"contratos.csv",
              *(root/p/f"{p}_M5_5anos.txt" for p in USD_PAIRS)]:
        manifest["arquivos"][f.name] = hashlib.sha256(f.read_bytes()).hexdigest()
    (out/"manifesto.json").write_text(json.dumps(manifest,indent=2))


def tester(out,detail):
    subset = detail[(detail.par=="EURUSD.sd") & (detail.extra==0) &
                    (detail.entrada>=pd.Timestamp("2025-12-01")) &
                    (detail.saida<pd.Timestamp("2026-11-25")) &
                    (detail.etapa=="Contínuo") & (detail.motivo!="fim")]
    subset = subset.sort_values(["ambigua","entrada"],ascending=[False,True]).drop_duplicates("entrada")
    if subset.empty:
        return
    sample = subset.head(8).sort_values("entrada").copy()
    sample["caso"] = np.arange(len(sample))+1
    write_table(sample,out/"amostra_mt5.csv")
    lines = []
    for r in sample.itertuples():
        lines.append(f"{{D'{r.entrada:%Y.%m.%d %H:%M}',D'{r.saida:%Y.%m.%d %H:%M}',"
                     f'{r.lado},{r.preco_entrada:.10f},{r.stop:.10f},{r.alvo:.10f},"{r.motivo}",false,false}}')
    template = Path(__file__).with_suffix(".mq5").read_text()
    (out/"AutoxConferencia.mq5").write_text(template.replace("/*CASES*/",",\n".join(lines)))


def make_page(out,results,detail,groups,ctr,ok,zone):
    cases = results[results.etapa=="Contínuo"].copy()
    measured = detail.assign(r1=detail.mfe_r>=.99999,r2=detail.mfe_r>=1.99999,r3=detail.mfe_r>=2.99999,
                             verificadas=detail.confere & detail.sinal_ok)
    agg = measured.groupby("id").agg(bruto=("bruto_bid","sum"),spread=("spread_rs","sum"),
        desl=("deslizamento_rs","sum"),swap=("swap_rs","sum"),mfe=("mfe_r","median"),mae=("mae_r","median"),
        r1=("r1","sum"),r2=("r2","sum"),r3=("r3","sum"),dupla=("ambigua","sum"),
        conferidas=("verificadas","sum"),avaliados=("voltou_1r_24h","count"),recuperou=("voltou_1r_24h","sum"))
    cases = cases.join(agg,on="id")
    table = Path(__file__).with_suffix(".html").read_text()
    for label,df in (("__CASES__",cases),("__CONTROLS__",ctr),("__GROUPS__",groups[groups.id.isin(cases.id)])):
        table = table.replace(label,df.to_json(orient="records"))
    table = table.replace("__STATUS__","Conferência interna concluída" if ok else "Divergências encontradas. Consulte os CSV antes de interpretar.")
    (out/"diagnostico.html").write_text(table.replace("__ZONE__",zone))


if __name__=="__main__":
    parser=argparse.ArgumentParser()
    parser.add_argument("source",type=Path)
    parser.add_argument("root",type=Path)
    parser.add_argument("out",type=Path)
    parser.add_argument("--draws",type=int,default=10,choices=range(1,101))
    args=parser.parse_args()
    run(args.source,args.root,args.out,args.draws)
