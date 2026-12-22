// Observador exclusivo do Testador de Estrategias. Nenhuma ordem.
#property strict
struct Caso {
   datetime inicio;
   datetime fim;
   int lado;
   double entrada;
   double stop;
   double alvo;
   string motivo;
   bool ativo;
   bool visto;
};
Caso casos[]={
/*CASES*/
};
int OnInit(){
   if(!MQLInfoInteger(MQL_TESTER) || MQLInfoInteger(MQL_OPTIMIZATION) || _Symbol!="EURUSD.sd")
      return INIT_FAILED;
   return INIT_SUCCEEDED;
}
void OnTick(){
   MqlTick tick;
   if(!SymbolInfoTick(_Symbol,tick) || tick.bid<=0 || tick.ask<tick.bid) return;
   MqlDateTime dt;
   TimeToStruct(tick.time,dt);
   for(int i=0;i<ArraySize(casos);i++){
      if(casos[i].visto || tick.time<casos[i].inicio) continue;
      int s=casos[i].lado;
      if(!casos[i].ativo){
         if(tick.time>=casos[i].inicio+300){
            Print("Caso ",i+1," sem tick de entrada");
            casos[i].visto=true;
            continue;
         }
         double entrada=(s>0 ? tick.ask : tick.bid)+s*0.00001;
         Print("Caso ",i+1," entrada observada ",DoubleToString(entrada,5),
               " diferenca em pontos ",DoubleToString((entrada-casos[i].entrada)/_Point,1));
         casos[i].ativo=true;
      }
      double px=s>0 ? tick.bid : tick.ask;
      string motivo="";
      if(s*(px-casos[i].stop)<=0) motivo="stop";
      else if(s*(px-casos[i].alvo)>=0) motivo="alvo";
      else if(dt.day_of_week==5 && dt.hour>=20) motivo="sexta";
      if(motivo!="" || tick.time>=casos[i].fim+300){
         bool igual=motivo==casos[i].motivo && tick.time>=casos[i].fim && tick.time<casos[i].fim+300;
         Print("Caso ",i+1,igual ? " coincide " : " diverge ",TimeToString(tick.time,TIME_DATE|TIME_SECONDS),
               " gatilho=",motivo," previsto=",casos[i].motivo," em ",TimeToString(casos[i].fim));
         casos[i].visto=true;
      }
   }
}
void OnDeinit(const int reason){
   if(!MQLInfoInteger(MQL_TESTER)) return;
   for(int i=0;i<ArraySize(casos);i++)
      if(!casos[i].visto) Print("Caso ",i+1," incompleto");
}
