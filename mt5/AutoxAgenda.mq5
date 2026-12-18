// Economic calendar exporter only. Attach to a separate chart on the demo.
#property strict
#property version "1.10"

datetime last_ok=0;
void Publish()
{
   if(!TerminalInfoInteger(TERMINAL_CONNECTED) ||
      AccountInfoInteger(ACCOUNT_TRADE_MODE)!=ACCOUNT_TRADE_MODE_DEMO) return;
   datetime start=TimeTradeServer();
   if(start<=0 || (last_ok>0 && start>=last_ok && start-last_ok<300)) return;
   long login=AccountInfoInteger(ACCOUNT_LOGIN);
   string currencies[]={"EUR","GBP","AUD","NZD","USD"};
   string events="";
   int total=0;
   for(int i=0;i<ArraySize(currencies);i++)
   {
      MqlCalendarValue values[];
      ResetLastError();
      int n=CalendarValueHistory(values,start-86400,start+86400,NULL,currencies[i]);
      if(n<0 || GetLastError()!=0)
      {
         Print("Calendario incompleto: ",currencies[i]," erro ",GetLastError());
         return;
      }
      total+=n;
      for(int j=0;j<n;j++)
      {
         MqlCalendarEvent event;
         if(!CalendarEventById(values[j].event_id,event))
         {
            Print("Evento indisponivel: ",GetLastError());
            return;
         }
         if(event.importance!=CALENDAR_IMPORTANCE_HIGH) continue;
         string mode=event.time_mode==CALENDAR_TIMEMODE_DATETIME?"T":"D";
         events+="|"+currencies[i]+","+mode+","+TimeToString(values[j].time,TIME_DATE|TIME_MINUTES);
      }
   }
   if(total==0){Print("Sem dados do calendario");return;}
   datetime observed=TimeTradeServer();
   if(observed<start || observed-start>120 || login!=AccountInfoInteger(ACCOUNT_LOGIN)) return;
   string path="DWX\\AutoxAgenda_"+IntegerToString(login)+".txt";
   int file=FileOpen(path,FILE_READ|FILE_WRITE|FILE_TXT|FILE_ANSI|FILE_SHARE_READ);
   if(file==INVALID_HANDLE){Print("Erro ao abrir agenda: ",GetLastError());return;}
   string record=TimeToString(observed,TIME_DATE|TIME_SECONDS)+events+"|OK\r\n";
   if(FileSeek(file,0,SEEK_END) && FileWriteString(file,record)==(uint)StringLen(record))
   {
      FileFlush(file);
      last_ok=observed;
   }
   else Print("Falha ao salvar calendario: ",GetLastError());
   FileClose(file);
}
int OnInit(){
   if(!EventSetTimer(60)) return INIT_FAILED;
   Publish();
   return INIT_SUCCEEDED;
}
void OnTimer(){Publish();}
void OnDeinit(const int reason){EventKillTimer();}
