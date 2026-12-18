# AutoXTrade em simulação no Mac

O monitor solicita preços e históricos ao DWX e mantém os testes localmente. Feche a instância manual com Control + C antes da instalação. Mantenha o MT5 aberto na demo com o DWX e o calendário em gráficos separados. O serviço não abre o MT5 e não envia ordens.

Na raiz do projeto, substitua NUMERO pelo login da demonstração.

```bash
bash backend/paper/agenda_mac.sh
bash backend/paper/start_mac.sh NUMERO
bash backend/paper/annual_mac.sh NUMERO
```

Compile AutoxAgenda.mq5 no MetaEditor com F7 e confira que continua anexado ao gráfico. A versão 1.10 tenta novamente a cada minuto em caso de falha e espaça publicações bem-sucedidas por cinco minutos. Não substitui eventos perdidos por informação posterior. A janela de cobertura aceita somente registros anteriores à decisão e com até 20 minutos. Sem cobertura, somente Controle e Noticias deixam de abrir posições novas.

## Monitor

O serviço inicia no login do usuário. O Mac precisa ter acesso a Documentos, Mesa e aos dados locais do MT5. O supervisor usa caffeinate para evitar repouso por inatividade enquanto roda. O fechamento da tampa e o desligamento podem interromper a execução. O painel fica em http://127.0.0.1:8766 e a banca compartilhada em /banca. O painel pode abrir antes da primeira atualização de todos os pares.

O LaunchAgent reinicia o processo em caso de saída. O supervisor encerra somente seu próprio monitor após 10 minutos sem progresso do ciclo. Confira ~/Library/Logs/AutoxTrade/NUMERO/monitor.log e erros.log. Os alertas locais dependem das permissões de notificações. Mercado fechado também pode disparar aviso de M5 sem avanço. Para remover a inicialização automática e parar o monitor, mantendo os dados, execute:

```bash
bash backend/paper/start_mac.sh NUMERO --remove
```

Dados em ~/Desktop/Autoxtrade-M5/Monitor/NUMERO. Os JSON por símbolo guardam as velas recebidas desde o aquecimento. Os arquivos .decisoes.json guardam indicadores das velas completas e candidatos desde o início de cada simulação. banca.json contém o último ciclo sincronizado com as posições simuladas. O diário CSV continua mostrando as bancas individuais. Lacunas de origem podem impedir a recomposição integral de um período.

## Banca compartilhada

Uma alternativa por estratégia, capital inicial e tamanho mínimo. Todas as moedas competem por uma posição. A primeira entrada elegível tem prioridade, com desempate alfabético. Não ocorre reentrada no mesmo M5 da saída. Atualiza o volume com saldo realizado e arredonda para baixo pelo incremento. Risco planejado de até 1% na distância ao stop com deslizamento de saída estimado. Swaps, diferenças na execução e saltos de preço podem ampliar a perda. Os três pares sem taxas informadas usam swap zero. O passo de 1.000 unidades foi observado no EURUSD.sd. Os passos de 10 e 100 são cenários hipotéticos.

## Testes anuais

O último comando usa a mesma pasta DWX e um bloqueio entre consultas para coletar os quatro históricos por mês. Reutiliza meses salvos. Se houver falha de conexão, repita o comando. Abre a localização de Resultados.zip na Mesa em Autoxtrade-M5/Comparacao-*. A coleta e o monitor devem estar na mesma versão.

As quatro séries são reunidas em uma banca. Os períodos de dezembro de 2025 a julho de 2026 e de agosto a novembro de 2026 começam com saldos independentes. O segundo usa apenas o passado no aquecimento. Esses meses já foram avaliados em estudos anteriores e não são uma amostra inédita. Os testes são exploratórios. Cada período encerra posições remanescentes na última vela. As regras de saída são fixas para comparar entradas, sem trailing ou reversão.

- DiDi usa o sinal técnico e stop da estratégia original em cada período, sem filtro adicional de outros períodos.
- Rompimento usa fechamento além do máximo ou mínimo das 20 velas anteriores.
- Retração usa toque e retorno à média de 20 períodos na direção da inclinação de cinco velas, com corpo na mesma direção.
- Rompimento e retração usam stop a 1,5 ATR do fechamento. Os alvos são 1,5, 2 e 3 vezes a distância entre entrada e stop.
- Exige períodos completos e preço de abertura M5 no instante seguinte. Em vela ambígua prevalece o stop. Usa câmbio de R$ 5, margem de 1 para 500, comissão zero, 0,1 pip de deslizamento por lado e spread de 1,3 a 3 pips, mais 0,5 pip no ensaio adicional.
- Os arquivos de cobertura contam intervalos acima de cinco minutos, incluindo pausas de negociação. Conferir antes de interpretar resultados. A queda máxima considera os saldos realizados.

## Migração de um processo manual e retomada anual

Use `bash backend/paper/start_mac.sh NUMERO --replace-manual` para trocar a instância manual pelo supervisor. O instalador confere o usuário, o comando, a conta, o arquivo de bloqueio e o processo que escuta na porta 8766. Antes de interromper o processo com SIGINT, copia os arquivos de dados para a pasta backup-monitor-* e repete a verificação. Se a identificação falhar, encerre somente o monitor manual com Control + C. Não remova o arquivo de bloqueio.

Se o pedido mensal falhar, o coletor tenta intervalos menores. Meses pendentes são informados e os demais continuam sendo salvos. Repita o comando anual para retomar os meses que faltaram. Uma conta diferente ou um comando DWX pendente interrompe a tentativa. O coletor não apaga comandos do MT5.
