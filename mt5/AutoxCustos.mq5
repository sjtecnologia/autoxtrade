// Script de leitura para a demo. Execute uma vez em qualquer gráfico.
#property strict
#property version "1.00"
void OnStart()
{
   if(!TerminalInfoInteger(TERMINAL_CONNECTED) ||
      AccountInfoInteger(ACCOUNT_TRADE_MODE)!=ACCOUNT_TRADE_MODE_DEMO)
   { Print("Conecte a conta demo"); return; }
   long login=AccountInfoInteger(ACCOUNT_LOGIN);
   string pairs[]={"EURUSD.sd","GBPUSD.sd","AUDUSD.sd","NZDUSD.sd"};
   string data="par;minimo;passo;maximo;compra;venda;spread_pips;alavancagem;servidor\r\n";
   for(int i=0;i<ArraySize(pairs);i++)
   {
      string s=pairs[i];
      MqlTick tick;
      if(!SymbolSelect(s,true) || !SymbolInfoTick(s,tick) || tick.ask<=tick.bid || tick.bid<=0 ||
         SymbolInfoInteger(s,SYMBOL_TRADE_MODE)!=SYMBOL_TRADE_MODE_FULL ||
         SymbolInfoInteger(s,SYMBOL_SWAP_MODE)!=SYMBOL_SWAP_MODE_POINTS ||
         SymbolInfoInteger(s,SYMBOL_SWAP_ROLLOVER3DAYS)!=WEDNESDAY ||
         SymbolInfoInteger(s,SYMBOL_DIGITS)!=5 ||
         SymbolInfoDouble(s,SYMBOL_TRADE_CONTRACT_SIZE)!=100000)
      { Print("Confira contrato, swap e cotação de ",s," e execute novamente"); return; }
      data+=StringFormat("%s;%.8f;%.8f;%.8f;%.8f;%.8f;%.4f;%I64d;%s\r\n",s,
         SymbolInfoDouble(s,SYMBOL_VOLUME_MIN)*100000,
         SymbolInfoDouble(s,SYMBOL_VOLUME_STEP)*100000,
         SymbolInfoDouble(s,SYMBOL_VOLUME_MAX)*100000,
         SymbolInfoDouble(s,SYMBOL_SWAP_LONG),SymbolInfoDouble(s,SYMBOL_SWAP_SHORT),
         (tick.ask-tick.bid)*10000,AccountInfoInteger(ACCOUNT_LEVERAGE),
         TimeToString(TimeTradeServer(),TIME_DATE|TIME_SECONDS));
   }
   if(login!=AccountInfoInteger(ACCOUNT_LOGIN)) return;
   string name="DWX\\AutoxCustos_"+IntegerToString(login)+".csv";
   int f=FileOpen(name,FILE_WRITE|FILE_TXT|FILE_ANSI);
   if(f==INVALID_HANDLE){ Print("Erro ao criar arquivo ",GetLastError()); return; }
   uint n=FileWriteString(f,data);
   FileClose(f);
   if(n==(uint)StringLen(data)) Print("Custos exportados para ",name);
   else Print("Falha ao gravar custos");
}
