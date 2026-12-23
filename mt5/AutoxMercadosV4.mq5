// Demo only. Data export, no trade requests.
#property strict
#property version "4.00"
#property script_show_inputs
input string Overrides=""; // Ex.: NAS100=USTEC.sd,SP500=US500.sd
string labels[]={"XAUUSD","XAGUSD","NAS100","SP500","DJ30","BTCUSD","ETHUSD","EURUSD","GBPUSD","AUDUSD","NZDUSD","USDJPY","USDCHF","USDCAD"};
string aliases[]={"XAUUSD|GOLD","XAGUSD|SILVER","NAS100|USTEC|US100|USTECH|USTECH100|NASDQ100|NASDAQ100|UT100|USNDAQ100","SP500|US500|SPX500|SP500ROLL|USA500","DJ30|US30|DJI30|DOW30|WS30|DJIA|USA30","BTCUSD","ETHUSD","EURUSD","GBPUSD","AUDUSD","NZDUSD","USDJPY","USDCHF","USDCAD"};
string folder;
long login;
bool demo(){
   return TerminalInfoInteger(TERMINAL_CONNECTED) && AccountInfoInteger(ACCOUNT_LOGIN)==login &&
          AccountInfoInteger(ACCOUNT_TRADE_MODE)==ACCOUNT_TRADE_MODE_DEMO && AccountInfoString(ACCOUNT_CURRENCY)=="USD";
}
int score(string s,int j){
   string x=s;
   StringToUpper(x);
   StringReplace(x,"-","");
   StringReplace(x,"_","");
   StringReplace(x,"&","");
   string names[];
   int n=StringSplit(aliases[j],'|',names);
   for(int k=0;k<n;k++){
      if(StringFind(x,names[k])!=0) continue;
      string tail=StringSubstr(x,StringLen(names[k]));
      if(tail==".SD") return 100;
      if(tail==".LV") return 95;
      if(tail=="") return 90;
      if(tail==".X") return 70;
      if(tail=="ROLL" || StringFind(tail,"ROLL.")==0 || StringFind(tail,".")==0 || tail=="CASH") return 65;
   }
   return 0;
}
string choose(int j){
   string options[];
   int count=StringSplit(Overrides,',',options);
   for(int k=0;k<count;k++){
      string kv[];
      if(StringSplit(options[k],'=',kv)==2 && kv[0]==labels[j]) return kv[1];
   }
   string best="";
   int rank=0;
   int n=SymbolsTotal(false);
   for(int i=0;i<n;i++){
      string s=SymbolName(i,false);
      int r=score(s,j);
      if(r<=rank || !SymbolSelect(s,true)) continue;
      if(SymbolInfoInteger(s,SYMBOL_TRADE_MODE)!=SYMBOL_TRADE_MODE_FULL ||
         SymbolInfoInteger(s,SYMBOL_CHART_MODE)!=SYMBOL_CHART_MODE_BID ||
         SymbolInfoInteger(s,SYMBOL_EXPIRATION_TIME)>0) continue;
      best=s;
      rank=r;
   }
   return best;
}
// Estimate in account currency at several valid volumes. No order is sent.
bool measure(string s,MqlTick &q,double vol,double step,double mx,double tick,
             double &buy,double &sell,double &factor,double &marginProbe,
             double &profitProbe,double &delta,string &why){
   buy=0; sell=0; factor=0; marginProbe=0; profitProbe=0; delta=0;
   int eb=0,es=0,ep=0,eq=0;
   double volumes[4];
   volumes[0]=vol;
   volumes[1]=MathMax(1.0,vol);
   volumes[2]=MathMax(10.0,vol);
   volumes[3]=MathMax(100.0,vol);
   for(int roundNo=0;roundNo<3 && !IsStopped();roundNo++){
      if(!demo()) return false;
      for(int k=0;k<4;k++){
         double lots=NormalizeDouble(vol+MathFloor((MathMin(mx,volumes[k])-vol)/step+1e-8)*step,8);
         if(lots<=0 || lots>mx+1e-8) continue;
         if(marginProbe==0){
            double b=0,a=0;
            ResetLastError();
            bool bok=OrderCalcMargin(ORDER_TYPE_BUY,s,lots,q.ask,b);
            eb=GetLastError();
            ResetLastError();
            bool aok=OrderCalcMargin(ORDER_TYPE_SELL,s,lots,q.bid,a);
            es=GetLastError();
            if(bok && aok && MathMin(b,a)>0){
               buy=b/lots;
               sell=a/lots;
               marginProbe=lots;
            }
         }
         if(factor==0){
            // A larger adverse move avoids zero or one-cent rounded P/L.
            double ticks=MathMax(1.0,MathMin(10000.0,MathFloor(q.bid*0.01/tick)));
            double move=ticks*tick;
            if(q.ask<=move) continue;
            double p1=0,p2=0;
            ResetLastError();
            bool ok1=OrderCalcProfit(ORDER_TYPE_BUY,s,lots,q.ask,q.ask-move,p1);
            ep=GetLastError();
            ResetLastError();
            bool ok2=OrderCalcProfit(ORDER_TYPE_SELL,s,lots,q.bid,q.bid+move,p2);
            eq=GetLastError();
            if(ok1 && ok2 && MathMax(p1,p2)<=-0.50){
               factor=MathMax(-p1,-p2)/move/lots;
               profitProbe=lots;
               delta=move;
            }
         }
         if(marginProbe>0 && factor>0) return true;
      }
      Sleep(400);
   }
   // USD profit instruments only. Do not invent margin when it is missing.
   if(factor==0 && SymbolInfoString(s,SYMBOL_CURRENCY_PROFIT)=="USD"){
      double tv=SymbolInfoDouble(s,SYMBOL_TRADE_TICK_VALUE_LOSS);
      if(tv>0) factor=tv/tick;
   }
   if(marginProbe>0 && factor>0) return true;
   why=StringFormat("margem=%s compra=%d venda=%d valor=%s lucroCompra=%d lucroVenda=%d",
          (marginProbe>0?"ok":"ausente"),eb,es,(factor>0?"ok":"ausente"),ep,eq);
   return false;
}

string dump(int j,string s,int manifest){
   if(s=="" || !SymbolSelect(s,true)) return "nao localizado";
   if(SymbolInfoInteger(s,SYMBOL_TRADE_MODE)!=SYMBOL_TRADE_MODE_FULL ||
      SymbolInfoInteger(s,SYMBOL_CHART_MODE)!=SYMBOL_CHART_MODE_BID ||
      SymbolInfoInteger(s,SYMBOL_EXPIRATION_TIME)>0) return "contrato incompativel";
   string profit=SymbolInfoString(s,SYMBOL_CURRENCY_PROFIT);
   bool inverse=profit!="USD";
   if(inverse && (j<11 || SymbolInfoString(s,SYMBOL_CURRENCY_BASE)!="USD" || profit!=StringSubstr(labels[j],3))) return "conversao nao suportada";
   MqlTick q;
   bool ready=false;
   for(int k=0;k<50 && !IsStopped();k++){
      if(SymbolInfoTick(s,q) && q.ask>q.bid && q.bid>0){ready=true;break;}
      Sleep(100);
   }
   if(!ready) return "sem cotacao com spread";
   double point=SymbolInfoDouble(s,SYMBOL_POINT),tick=SymbolInfoDouble(s,SYMBOL_TRADE_TICK_SIZE);
   double vol=SymbolInfoDouble(s,SYMBOL_VOLUME_MIN),step=SymbolInfoDouble(s,SYMBOL_VOLUME_STEP);
   double mx=SymbolInfoDouble(s,SYMBOL_VOLUME_MAX);
   double buy,sell,factor,marginProbe,profitProbe,delta;
   string why="calculo interrompido";
   if(vol<=0 || step<=0 || mx<vol || point<=0 || tick<=0 || !demo()) return "especificacao invalida";
   if(!measure(s,q,vol,step,mx,tick,buy,sell,factor,marginProbe,profitProbe,delta,why)) return why;
   if(inverse) factor=SymbolInfoDouble(s,SYMBOL_TRADE_CONTRACT_SIZE);
   if(factor<=0) return "tamanho de contrato invalido";
   string method=inverse?"conversao":(profitProbe>0?"OrderCalcProfit":"tick_value_loss");
   Print(s," margem por lote ",buy," / ",sell," fator ",factor," via ",method);
   int f=FileOpen(folder+labels[j]+".csv",FILE_WRITE|FILE_CSV|FILE_ANSI,';');
   if(f==INVALID_HANDLE) return "erro de arquivo";
   FileWrite(f,"time","open","high","low","close","spread","volume");
   int total=0;
   MqlDateTime now;
   TimeToStruct(TimeTradeServer(),now);
   now.day=1;
   now.hour=0;
   now.min=0;
   now.sec=0;
   datetime until=StructToTime(now);
   for(int y=2021;y<=now.year && !IsStopped();y++){
      datetime a=StringToTime(IntegerToString(y)+".12.01 00:00");
      datetime b=StringToTime(IntegerToString(y+1)+".12.01 00:00");
      if(y>=2026) break;
      if(a>=until) break;
      if(b>until) b=until;
      MqlRates rates[];
      int n=-1;
      for(int tries=0;tries<3 && !IsStopped();tries++){
         if(!demo()){FileClose(f);return "conexao alterada";}
         ResetLastError();
         n=CopyRates(s,PERIOD_M15,a,b-1,rates);
         if(n>0 && rates[0].time<a+7*86400 && rates[n-1].time>b-7*86400) break;
         Print(s," ",y," barras ",n," erro ",GetLastError());
         Sleep(800);
      }
      for(int i=0;i<n;i++){
         if(FileWrite(f,TimeToString(rates[i].time,TIME_DATE|TIME_MINUTES),rates[i].open,rates[i].high,
            rates[i].low,rates[i].close,rates[i].spread,rates[i].tick_volume)==0){FileClose(f);return "erro de gravacao";}
         total++;
      }
   }
   FileClose(f);
   if(total==0) return "sem historico";
   if(FileWrite(manifest,labels[j],s,total,point,tick,vol,step,mx,factor,(int)inverse,buy,sell,q.bid,
      q.ask-q.bid,SymbolInfoInteger(s,SYMBOL_TRADE_STOPS_LEVEL)*point,method,marginProbe,profitProbe,delta)==0) return "erro de manifesto";
   return "ok";
}
// Times are server times. A failed query never marks the calendar complete.
bool exportNews(){
   int file=FileOpen(folder+"news.csv",FILE_WRITE|FILE_CSV|FILE_ANSI,';');
   if(file==INVALID_HANDLE) return false;
   bool valid=FileWrite(file,"time","mode")>0;
   for(int y=2021;y<2026 && valid;y++){
      datetime a=StringToTime(IntegerToString(y)+".12.01 00:00");
      datetime b=StringToTime(IntegerToString(y+1)+".12.01 00:00");
      MqlCalendarValue values[];
      ResetLastError();
      int n=CalendarValueHistory(values,a,b-1,NULL,"USD");
      if(n<=0 || GetLastError()!=0){Print("Calendario USD incompleto ",y);valid=false;break;}
      for(int k=0;k<n;k++){
         if(IsStopped() || !demo()){valid=false;break;}
         MqlCalendarEvent ev;
         if(!CalendarEventById(values[k].event_id,ev)){valid=false;break;}
         if(ev.importance!=CALENDAR_IMPORTANCE_HIGH) continue;
         string mode=ev.time_mode==CALENDAR_TIMEMODE_DATETIME?"T":"D";
         if(FileWrite(file,TimeToString(values[k].time,TIME_DATE|TIME_MINUTES),mode)==0){valid=false;break;}
      }
   }
   if(valid) valid=FileWrite(file,"END","OK")>0;
   FileClose(file);
   return valid;
}
void OnStart(){
   login=AccountInfoInteger(ACCOUNT_LOGIN);
   if(!demo() || login!=1316651){Print("Use a demo 1316651 em USD conectada.");return;}
   folder="AutoxV4\\"+IntegerToString(login)+"_"+IntegerToString((long)TimeLocal())+"_"+IntegerToString((long)GetTickCount())+"\\";
   int f=FileOpen(folder+"contracts.csv",FILE_WRITE|FILE_CSV|FILE_ANSI,';');
   int log=FileOpen(folder+"status.csv",FILE_WRITE|FILE_CSV|FILE_ANSI,';');
   if(f==INVALID_HANDLE || log==INVALID_HANDLE){Print("Erro ao criar pasta ",GetLastError());return;}
   FileWrite(f,"asset","symbol","rows","point","tick","minimum","step","maximum","factor","inverse","buy","sell","reference","spread","stops","method","margin_probe","profit_probe","delta");
   FileWrite(log,"asset","symbol","status");
   for(int j=2;j<=5 && !IsStopped() && demo();j++){
      string s=choose(j);
      string status=dump(j,s,f);
      FileWrite(log,labels[j],s,status);
      Print(labels[j]," ",s," ",status);
   }
   FileClose(f);
   FileClose(log);
   if(!IsStopped() && demo() && !exportNews()) Print("Filtro de noticias indisponivel");
   if(!IsStopped() && demo()){
      int endfile=FileOpen(folder+"done.txt",FILE_WRITE|FILE_TXT|FILE_ANSI);
      if(endfile!=INVALID_HANDLE){
         FileWriteString(endfile,IntegerToString(login));
         FileClose(endfile);
         Print("AutoxMercadosV4 concluido ",folder);
      }
   }
}
