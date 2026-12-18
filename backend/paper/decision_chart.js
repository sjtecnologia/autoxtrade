// The same strategy bars used by compare(), timed by their close on the MT5 server.
const marketChart = (() => {
  const $ = id => document.getElementById(id);
  let green='#007b67', red='#bc4253', blue='#185bd3', gold='#ae6000', purple='#7640bb', gray='#637b92';
  const side = v => v==='buy'?'Compra':'Venda';
  const why = v => ({SL_HIT:'stop', TP_HIT:'alvo', reversao:'reversão'})[v] || v;
  const num = (x,n=5) => x.toFixed(n).replace('.',',');
  const time = t => t.slice(8,10)+'/'+t.slice(5,7)+' '+t.slice(11);
  let zoom=1,drag=null;
  let key, raw=false, focus=null, until=null, draw;
  window.addEventListener('resize',()=>draw?.());
  return function(item,a) {
    const night=document.body.classList.contains('dark');
    [green,red,blue,gold,purple,gray]=night?['#48dab4','#ff8696','#7daaff','#ffbd70','#be9aff','#aec3da']:['#007b67','#bc4253','#185bd3','#ae6000','#7640bb','#637b92'];
    const ink=night?'#dfefff':'#192c46';
    const panel=$('market'), c=$('candles'), profile=a.perfil;
    const period=profile==='H1'?60:profile.startsWith('M30')?30:15;
    const context=a.simbolo+profile;
    if(context!==key){key=context;raw=false;focus=until=null}
    const bars=item.chart?.[raw?5:period];
    panel.hidden=!bars?.length;
    if(panel.hidden){draw=null;return}
    const switchView=value=>{raw=value;focus=until=null;marketChart(item,a)};
    $('period').onclick=()=>switchView(false);
    $('m5').onclick=()=>switchView(true);
    $('period').textContent=period===60?'H1 · sinais':'M'+period+' · sinais';
    $('period').setAttribute('aria-pressed',String(!raw));
    $('m5').setAttribute('aria-pressed',String(raw));
    $('marketTitle').textContent=a.simbolo+' · '+profile;
    const legend=(color,name)=>'<b style="color:'+color+'">'+name+'</b>';
    $('keys').innerHTML=(raw?'':legend(blue,'━ MM3')+legend(gold,'━ MM8')+legend(purple,'━ MM20')+
      legend(gray,'┄ Bollinger')+legend(green,'┄ Suporte')+legend(red,'┄ Resistência')+legend(ink,'◆ Sinal'))+
      legend(green,'▲ Compra')+legend(red,'▼ Venda')+legend(ink,'× Saída');
    const trades=a.aberta?[...a.trades,a.aberta]:a.trades;
    const decisions=item.chart[period];
    const origin=decisions.find(r=>r.end===trades.at(-1)?.start);
    $('entry').disabled=!origin;
    $('entry').title=origin?'Ver vela que gerou a última entrada':'Sem entrada nas últimas 180 velas da estratégia';
    $('entry').onclick=()=>{
      if(!origin)return;
      raw=false;focus=origin.t;
      const idx=decisions.indexOf(origin);
      until=decisions[idx+8]?.t||null;
      marketChart(item,a)
    };
    const events=[];
    for(const p of trades){
      const cause=decisions.find(r=>r.end===p.start);
      const detail=cause?.signal?' · ADX '+num(cause.ADX_14,1)+' · stop inicial '+num(cause.stop)+' · alvo '+num(cause.target):'';
      events.push({t:p.start,mark:p.side==='buy'?'▲':'▼',color:p.side==='buy'?green:red,
        label:side(p.side)+' a '+num(p.price)+' · '+p.units+' un.'+detail});
      if(p!==a.aberta)events.push({t:p.end,mark:'×',color:ink,label:'Saída por '+why(p.reason)});
    }
    const last=bars.at(-1);
    const recent=events.filter(e=>e.t>=last.end).map(e=>time(e.t)+' '+e.label);
    $('explain').textContent='Velas fechadas no horário do MT5. Toque ou use as setas para inspecionar. '+
      (raw?'As execuções são agrupadas por vela de 5 minutos.':'O sinal é avaliado no fechamento. A entrada simulada usa a abertura M5 seguinte, se houver saldo, margem e posição livre.')+
      (recent.length?' Após a última vela fechada · '+recent.join(' · '):'');
    const sr=['M30_SR','M30_Completa'].includes(profile);
    const trend=['M30_Tendencia','M30_Completa'].includes(profile);
    const calendar=['M30_Controle','M30_Noticias'].includes(profile);
    function eligible(b){
      return b.signal && (profile!=='MTF_horas'||b.session)
        && (!sr||b['room_'+b.signal]) && (!trend||b.regime===(b.signal==='buy'?1:-1))
        && (!calendar||b.news==='clear'||(profile==='M30_Controle'&&b.news==='blocked'))
    }
    draw=()=>{
      if(panel.hidden || !c.clientWidth)return;
      const w=c.clientWidth,h=c.clientHeight,scale=Math.min(3,window.devicePixelRatio||1);
      const count=Math.min(bars.length,Math.max(9,Math.min(180,Math.floor((w-70)/(10*zoom)))));
      const end=until?Math.max(count,bars.findIndex(b=>b.t===until)+1):bars.length;
      const shown=bars.slice(end-count,end);
      let pick=shown.findIndex(b=>b.t===focus);
      if(pick<0)pick=count-1;
      const b=shown[pick];
      const page=n=>{const e=Math.min(bars.length,Math.max(count,end+n));until=e===bars.length?null:bars[e-1].t;focus=null;draw()};
      $('older').disabled=end<=count;$('newer').disabled=end===bars.length;
      $('older').onclick=()=>page(-count+1);$('newer').onclick=()=>page(count-1);
      $('latest').onclick=()=>{focus=until=null;draw()};
      const width=w-66,dx=width/count,x=i=>(i+.5)*dx;
      function select(i){
        i=Math.max(0,Math.min(bars.length-1,i));
        if(i<end-count||i>=end)page(i<end-count?-1:1);
        focus=bars[i].t;draw()
      }
      function magnify(factor){
        zoom=Math.max(0.25,Math.min(5,zoom*factor));draw()
      }
      $('plus').onclick=()=>magnify(1.3);$('minus').onclick=()=>magnify(1/1.3);
      c.onwheel=e=>{if(e.ctrlKey||e.metaKey)return;e.preventDefault();magnify(e.deltaY<0?1.15:1/1.15)};
      const point=e=>{const i=Math.floor(e.offsetX/dx);if(i>=0&&i<count&&i!==pick)select(end-count+i)};
      c.onpointerdown=e=>{drag={x:e.clientX,end};c.setPointerCapture(e.pointerId);point(e)};
      c.onpointermove=e=>{
        if(!drag){if(e.pointerType==='mouse')point(e);return}
        const delta=Math.round((e.clientX-drag.x)/dx);
        if(delta||drag.end!==end)page(drag.end-end-delta)
      };
      c.onlostpointercapture=c.onpointerup=c.onpointercancel=()=>{drag=null};
      c.onkeydown=e=>{if(['ArrowLeft','ArrowRight'].includes(e.key)){e.preventDefault();select(end-count+pick+(e.key==='ArrowLeft'?-1:1))}};
      c.width=Math.round(w*scale);c.height=Math.round(h*scale);
      const g=c.getContext('2d');g.scale(scale,scale);g.font='11px system-ui';
      function line(x1,y1,x2,y2,color,dash=[]){
        g.strokeStyle=color;g.setLineDash(dash);g.beginPath();g.moveTo(x1,y1);g.lineTo(x2,y2);g.stroke();g.setLineDash([])
      }
      function label(s,X,Y,color,align='left'){
        g.fillStyle=color;g.textAlign=align;g.fillText(s,X,Y)
      }
      function curve(field,y,color,dash=[]){
        g.strokeStyle=color;g.lineWidth=1.35;g.setLineDash(dash);g.beginPath();
        shown.forEach((r,i)=>g.lineTo(x(i),y(r[field])));g.stroke();g.lineWidth=1;g.setLineDash([])
      }
      const top=24,bottom=raw?h-42:h-200;
      const selected=trades.find(p=>p.start<b.end&&(p===a.aberta||p.end>=b.t)) ||
        trades.find(p=>p.start===b.end) || (b===last?a.aberta:null);
      const levels=[];
      if(selected?.target){
        const live=selected===a.aberta&&b===last;
        levels.push(['Entrada',selected.price,blue],[live?'Stop atual':'Stop inicial',live?selected.current_stop:selected.stop,red],['Alvo',selected.target,green])
      }
      $('levels').textContent=levels.map(([name,v])=>name+' '+num(v)).join(' · ');
      const limits=levels.map(l=>l[1]);
      const bands=!raw&&shown.every(r=>r.support!=null&&r.resistance!=null);
      if(bands)for(const r of shown)limits.push(r.support,r.resistance);
      $('regime').textContent=!raw&&b.atr!=null?['Baixa','Lateral ou indefinido','Alta'][1+b.regime]+
        ' · ATR '+num(b.atr)+(b.support!=null?' · Suporte '+num(b.support)+' · Resistência '+num(b.resistance):''):'';

      const high=Math.max(...limits,...shown.flatMap(r=>raw?[r.high]:[r.high,r.bb_upper,r.ma3,r.ma8,r.ma20]));
      const low=Math.min(...limits,...shown.flatMap(r=>raw?[r.low]:[r.low,r.bb_lower,r.ma3,r.ma8,r.ma20]));
      const y=v=>bottom-(v-low)*(bottom-top)/(high-low||1);
      g.fillStyle=night?'#203c56':'#eaf1fa';g.fillRect(pick*dx,0,dx,h-20);
      for(let j=0;j<=4;j++){
        const p=low+(high-low)*j/4;line(0,y(p),width,y(p),night?'#30475e':'#dfe8ef');label(num(p),width+6,y(p)+4,gray)
      }
      if(!raw){
        if(bands){curve('support',y,green,[7,5]);curve('resistance',y,red,[7,5])}
        for(const f of ['bb_upper','bb_lower'])curve(f,y,gray,[4,3]);
        curve('ma3',y,blue);curve('ma8',y,gold);curve('ma20',y,purple)
      }
      const within=r=>events.filter(e=>e.t>=r.t&&e.t<r.end);
      shown.forEach((r,i)=>{
        const col=r.close>=r.open?green:red,X=x(i);
        line(X,y(r.high),X,y(r.low),col);
        g.fillStyle=col;g.fillRect(X-dx*.3,y(Math.max(r.open,r.close)),dx*.6,Math.max(1,Math.abs(y(r.open)-y(r.close))));
        if(!raw&&eligible(r))label('◆',X,y(r.high)-7,ink,'center');
        const marks=within(r);
        marks.slice(0,2).forEach((e,j)=>label(e.mark,X,y(r.low)+12+j*11,e.color,'center'))
      });
      for(const [name,value,col] of levels){
        const Y=y(value);
        line(0,Y,width,Y,col,[6,4]);
        g.fillStyle=night?'#102234':'#fff';g.fillRect(0,Y-11,114,14);
        label(name+' '+num(value),2,Y,col)
      }
      line(x(pick),0,x(pick),h-21,'#56748c',[2,4]);
      if(!raw){
        const max=Math.max(35,...shown.flatMap(r=>[r.ADX_14,r.DMP_14,r.DMN_14]));
        const adx=v=>h-111-v*47/max;
        const mag=Math.max(.00001,...shown.flatMap(r=>[Math.abs(r.didi_short),Math.abs(r.didi_long)]));
        const didi=v=>h-49-v*23/mag;
        label('ADX '+num(b.ADX_14,1),0,h-166,purple);
        label('+DI '+num(b.DMP_14,1),84,h-166,green);
        label('−DI '+num(b.DMN_14,1),156,h-166,red);
        line(0,adx(23),width,adx(23),gray,[3,3]);label('23',width+6,adx(23)+4,gray);
        curve('ADX_14',adx,purple);curve('DMP_14',adx,green);curve('DMN_14',adx,red);
        label('DiDi 3/8  '+num(b.didi_short*100,3)+'%',0,h-83,blue);
        label('20/8  '+num(b.didi_long*100,3)+'%',136,h-83,purple);
        line(0,didi(0),width,didi(0),gray,[3,3]);label('0',width+6,didi(0)+4,gray);
        curve('didi_short',didi,blue);curve('didi_long',didi,purple)
      }
      const ticks=Math.max(2,Math.floor(width/105));
      for(let i=0;i<ticks;i++){
        const idx=Math.round((count-1)*i/(ticks-1));
        label(time(shown[idx].t),x(idx),h-4,gray,i===0?'left':i===ticks-1?'right':'center')
      }
      $('ohlc').textContent=time(b.t)+' – '+b.end.slice(11)+'  ·  Abertura '+num(b.open)+'  ·  Máx. '+num(b.high)+'  ·  Mín. '+num(b.low)+'  ·  Fechamento '+num(b.close);
      const notes=within(b).map(e=>time(e.t)+' '+e.label), checks=$('checks');
      checks.replaceChildren();
      function check(ok,txt){
        const span=document.createElement('span');span.className=ok?'ok':'';
        span.textContent=(ok?'✓ ':'– ')+txt;checks.append(span)
      }
      if(!raw){
        const dir=Math.sign(b.DMP_14-b.DMN_14);
        check(b.didi_buy_signal||b.didi_sell_signal,'DiDi '+([b.didi_buy_signal?'compra':'',b.didi_sell_signal?'venda':''].filter(Boolean).join(' / ')||'sem sinal'));
        check(dir>0?b.didi_buy_signal:dir<0&&b.didi_sell_signal,'DMI na direção do DiDi');
        check(b.strength,'ADX ≥ 23 e subindo');check(b.expanding,'Bollinger em expansão acima de 105% da média');
        if(period===15)check(dir!==0&&dir===b.trend,'M30 e H1 alinhados com M15');
        if(profile==='MTF_horas')check(b.session,'Entrada das 07h às 19h59');
        if(sr)check(!!b.signal&&b['room_'+b.signal],'Rompimento ou espaço de 1 ATR');
        if(trend)check(!!b.signal&&b.regime===(b.signal==='buy'?1:-1),'Tendência alinhada');
        if(calendar)check(b.news==='clear'||(profile==='M30_Controle'&&b.news==='blocked'),b.news==='missing'?'Agenda ausente':profile==='M30_Controle'?'Agenda disponível':'Fora da janela de notícias');
        let message=b.signal?'Sinal base filtrado':'Sem sinal de entrada';
        if(eligible(b)){
          const trade=trades.find(p=>p.start===b.end);
          message='Sinal de '+side(b.signal).toLowerCase()+' · stop inicial '+num(b.stop)+' · alvo '+num(b.target);
          if(b.ready)message+=trade?' · Entrada simulada a '+num(trade.price):' · Sem entrada registrada nesta banca'
        }
        notes.push('Fechamento · '+(b.ready?'':'Antes do monitor · ')+message)
      }
      const match=(a.refusals||[]).find(r=>r.time===b.end&&!raw || raw&&r.time>=b.t&&r.time<b.end);
      if(match)notes.push('Recusa · '+match.reason);
      $('score').textContent=raw?'Execuções M5':checks.querySelectorAll('.ok').length+' de '+checks.children.length+' critérios atendidos';
      $('score').title='Contagem de condições técnicas, sem estimativa de probabilidade';
      $('readout').textContent=notes.join('  |  ')||'Sem execução simulada nesta vela'
    };
    draw()
  }
})();
