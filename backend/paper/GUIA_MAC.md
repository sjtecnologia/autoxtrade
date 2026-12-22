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

## Laboratório de banca compartilhada

Com o DWX da demo ativo, execute na raiz do projeto `caffeinate -i bash backend/paper/lab_mac.sh 1316651 3`. Use 3, 4 ou 5 anos completos encerrados em 30/11/2026. O primeiro comando instala o fonte em MQL5/Scripts. Abra o AutoxCustos.mq5 no MetaEditor, compile com F7 e execute o script uma vez no gráfico da demo pelo Navegador. Confira “Custos exportados” em Experts. Repita o comando. A captura é exigida novamente após 24 horas. O script não envia ordens e não substitui os EAs. Confira o limite de barras do MT5 se o histórico antigo faltar (para cinco anos, tente 500.000 ou mais e reinicie o terminal). O servidor pode não oferecer todo o intervalo.

Os meses salvos são reutilizados. Os 36 cenários combinam duas bancas, três riscos, dois spreads e três regras de volume. Cada cenário usa uma posição simultânea nos quatro pares somados. Em empate entram primeiro DiDi M30, DiDi H1, depois Retração H4 e em seguida a ordem alfabética dos pares. Cada entrada usa o saldo atualizado. O orçamento remanescente do dia e da semana do servidor limita o risco até o stop. Custos e saltos podem excedê-lo. A última posição fecha no fim da série. O histórico inclui períodos usados na seleção das estratégias.

O arquivo Laboratorio.zip inclui o painel local independente, contratos, cenários, diário e saldos mensais ligados por id. Os volumes de 10 e 100 unidades são hipóteses. Os custos são aproximações com swaps em pontos e triplo na quarta. O spread usa o maior entre a captura e a tabela por hora, mais o adicional do cenário. Monte Carlo sorteia meses completos com reposição usando semente fixa, preservando meses vazios. Os percentis e frequências são condicionais ao histórico, sem simular novas restrições de volume. Perder 50% ou mais é um indicador de perda grave, distinto de liquidação por margem. O painel ao vivo existente não é alterado.

## DiDi M30 isolada · saídas

Na raiz do projeto, rode `caffeinate -i bash backend/paper/exits_mac.sh 3`. O último número indica os anos já coletados (3, 4 ou 5). O cálculo lê os quatro arquivos M5 existentes e o contratos.csv do laboratório concluído mais recente. Para fixar outra captura, passe o caminho do CSV entre aspas após o número. Confira a origem no Terminal. O programa não acessa o MT5, não envia ordens e cria uma pasta Saidas-* em ~/Desktop/Autoxtrade-M5 sem substituir o estudo anterior.

- Saidas.zip reúne o painel, contratos, comparativo, diário do período completo, teste progressivo e capital por sinal. A coluna id liga diário e comparativo. A saída parcial aparece na mesma linha da posição, com data, quantidade e resultado próprios incluídos no resultado total.
- Cada variante altera uma única regra frente ao alvo original 3R. O stop inicial continua igual. Prazos contam horas corridas, inclusive fins de semana. Na sexta a variante Sexta bloqueia entradas a partir das 20h do servidor e fecha na primeira abertura disponível a partir desse horário. Um intervalo sem cotações pode atrasar a saída.
- Stops móveis e proteção só mudam na vela seguinte. Em dúvida entre stop e alvo prevalece o stop. O gatilho de 1R usa a distância inicial entre execução e stop. Parcial arredonda metade para baixo e mantém o restante até o desfecho original. Se não couberem dois volumes legais, a posição segue inteira.
- A simulação contínua reinveste o saldo. Cada janela anual reinicia a banca, aquece indicadores com dados anteriores disponíveis e encerra posições no fim. No progressivo escolhemos o melhor pior retorno nos dois spreads entre regras positivas com pelo menos 20 operações em ambos no ano anterior. Desempate por nome. Sem candidata não se opera. Estudo retrospectivo, sem amostra inédita.
- capital.csv estima, por sinal e no spread-base, o maior entre margem e risco monetário do volume mínimo dividido pela fração permitida. Ignora ocupação e limites já consumidos. Não representa capital seguro ou sugestão de depósito. A queda usa resultados realizados, sem marcação a mercado.

## Pacífico · DiDi M30 e fechamento semanal

Na raiz do projeto, com DWX_Server_MT5 conectado à demo, use `caffeinate -i bash backend/paper/pacific_mac.sh 1316651 5`. A janela de cinco anos vai de dezembro de 2021 a novembro de 2026. O script busca os meses ausentes pelo coletor da demo se o arquivo consolidado do par estiver ausente. Interrompe após esgotar as tentativas de um mês e preserva o trabalho já feito. Repita para retomar. Para usar os históricos de três anos já armazenados, substitua 5 por 3. Os anos devem ser comparados em janelas de igual duração. A versão aceita também 4 anos.

Por padrão usa o contratos.csv da última pasta Laboratorio-* com Laboratorio.zip na Mesa, sem atualizar spreads e swaps. Confira o caminho anunciado ou forneça o CSV como terceiro argumento. Na presença dos quatro arquivos consolidados, o cálculo usa somente dados locais. Não inicia nem interrompe o monitor e não envia ordens. Os arquivos vão para uma nova pasta Pacifico-* e o Finder revela Pacifico.zip.

- Os grupos operam separadamente uma posição de cada vez, em ordem de sinal e depois alfabética. Dupla reúne AUDUSD.sd e NZDUSD.sd. Quatro inclui também EURUSD.sd e GBPUSD.sd. Após sexta às 20h do servidor, a posição fecha na primeira abertura disponível e não há mais entradas até segunda. Uma lacuna pode atrasar a saída.
- Entradas DiDi M30 em velas fechadas. Cada um dos três stops usa seis alvos de 1 a 4R. O original mantém o cálculo DiDi. ATR e Progressivo iniciam a 2 ATR do preço executado. O progressivo protege o preço de entrada ao alcançar 1R e trava 1R após 2R, a partir da próxima vela de cinco minutos. Em disputa dentro da vela o stop prevalece. Uma abertura além do stop executa pelo preço de abertura. R não inclui o deslizamento de saída, que entra no dimensionamento.
- Dez testes adicionais usam ATR com alvo 3R. Inclinações H1 e H4 de MM20 em cinco velas fechadas. ATR entre 75% e 150% da mediana das 48 velas anteriores. Rompimento ou espaço de 1 ATR até o extremo das 20 velas anteriores. Volume de ticks acima da mediana de 20 velas anteriores. Conjunto aplica os cinco filtros. Horários de entrada incluem o início e excluem o fim. Pausa suspende entradas por 24 horas após três perdas consecutivas.
- Compare custos, risco e queda M5. A queda inclui o saldo realizado e valores de liquidação estimados em cada fechamento M5, sem extremos intravela. A alavancagem afeta o cálculo de margem. Limites diários e semanais usam saldo realizado. Volumes de 10 e 100 unidades são hipóteses. Os custos são estimados com os contratos arquivados e as hipóteses do laboratório.
- comparativo.csv contém todos os cenários. diario.csv inclui apenas as linhas marcadas com diario verdadeiro, ligadas por id. minimo_m5 é o menor patrimônio estimado durante a posição, incluindo a saída. direcao usa 1 para compra e -1 para venda. cobertura.csv mostra a série carregada e os intervalos superiores a cinco minutos, incluindo pausas normais.
- progressivo.csv e o painel separam seleção e teste. A partir do terceiro ano, para cada grupo, banca, risco e mínimo, a seleção exige pelo menos 20 operações e retorno positivo em todos os anos anteriores nos dois custos. Ordena por maior pior retorno, depois menor queda M5 e ordem dos identificadores. Sem candidata, os campos de resultado ficam vazios. Cada ano independente reinicia a banca e encerra posições no fim de novembro. O período completo mantém a banca e as posições entre anos. A escolha de hipóteses considerou resultados anteriores. Este é um estudo retrospectivo, sem garantia sobre dados futuros.

## MultiStrategy · oito regras e seleção adaptativa

Execute `caffeinate -i bash backend/paper/multi_mac.sh` na raiz do projeto. O laboratório lê os quatro históricos M5 de cinco anos do Pacífico, encerrados em novembro de 2026. Escolhe o contratos.csv do Pacífico concluído mais recente ou do Laboratório se necessário. Não se comunica com o terminal, não altera o monitor e não envia ordens. O Finder revela MultiStrategy.zip.

O horário das barras é o relógio do servidor. Por padrão usamos Europe/Athens como aproximação, pois os arquivos não informam a zona histórica. Se souber a zona IANA correta, passe-a como primeiro argumento e, se quiser, indique o caminho do CSV de contratos como segundo. Londres e Nova York usam a hora local de cada cidade com a respectiva mudança de horário. A convenção de 8h locais é uma hipótese de pesquisa.

### Sinais no fechamento de M30

- Price Action exige rompimento do extremo das 20 velas anteriores e na vela seguinte reteste com fechamento direcional além do nível.
- SMC é uma definição mecânica de três velas. A primeira varre um extremo de 20 períodos e volta. A segunda fecha além do extremo oposto da primeira e a terceira confirma um intervalo entre as faixas da primeira e da terceira.
- Londres e Nova York usam a faixa de 8h a 8h30 locais de cada cidade. Apenas o primeiro fechamento fora da faixa antes de meio-dia gera sinal.
- RSI de 14 períodos com bandas de Bollinger procura o retorno para dentro do limite após fechamento externo com RSI abaixo de 30 ou acima de 70. EMA usa cruzamento de 9 e 21 períodos. Donchian detecta o primeiro fechamento além do canal anterior de 20 períodos. DiDi usa a entrada do estudo anterior com stop normalizado para comparação.

Todas simulam entrada na abertura M5 seguinte, stop de 2 ATR, alvo de 3R e saída semanal de sexta a partir de 20h do servidor. Entradas são bloqueadas quando ATR supera duas vezes a mediana das 48 velas anteriores, após três perdas consecutivas por 24 horas e quando se esgota o orçamento de 2% ao dia ou 4% por semana. Os quatro pares disputam uma única posição em ordem cronológica, com desempate alfabético. Custos e hipóteses de volume iguais aos do Pacífico. Volume mínimo MT5 vem do contrato. As alternativas de 10 e 100 unidades são hipotéticas.

### Teste e arquivos

A cada dezembro a seleção progressiva usa somente os dois anos completos anteriores, com saldo inicial reiniciado em cada ano. As entradas são agrupadas pelo ADX de 14 períodos (tendência a partir de 25) e pelo bloco de seis horas do servidor. Para entrar no ano seguinte, uma regra precisa de pelo menos cinco operações e resultado positivo em cada um dos dois anos nos dois spreads naquele grupo. A adaptativa usa a maior média em reais por operação no pior desses quatro casos, com desempate pelo nome em ordem alfabética inversa. Sem candidata, fica de fora. O teste progressivo individual aplica o mesmo filtro à própria regra. As estatísticas anuais sem seleção são calculadas separadamente. Resultado progressivo composto usa o produto dos fatores anuais, com tamanho recalculado sobre a banca inicial de cada ano.

- resultados.csv inclui períodos independentes, estudo contínuo e testes progressivos. O diário contém os testes contínuos e progressivos e se liga pelo id. Em selecao.csv, hora é o início do bloco no servidor. cobertura.csv informa os intervalos acima de cinco minutos, inclusive fins de semana.
- criterios.csv informa os requisitos que faltaram em cada spread. Exigimos retorno contínuo positivo, 200 operações ou mais, fator de lucro superior a 1,30 com perdas observadas, queda M5 até 10%, quatro anos positivos e progressivo composto positivo com atividade nos três anos, tudo nos dois spreads. A adaptativa não possui cinco anos de teste e aparece em separado.
- As escolhas de regra e parâmetros consideraram pesquisas anteriores com os mesmos dados. As janelas progressivas reduzem o uso indevido de dados futuros, mas não constituem validação inédita. Os custos são estimativas e a queda M5 não captura extremos intravela.

## Diagnóstico do MultiStrategy

Na raiz do projeto execute `caffeinate -i bash backend/paper/diagnostic_mac.sh`. O script encontra o MultiStrategy.zip mais recente em MultiStrategy-* na pasta Autoxtrade-M5 da Mesa. Para escolher outra rodada, acrescente o caminho entre aspas e, opcionalmente, o número de sorteios de 1 a 100 (padrão 10). Use os mesmos quatro históricos M5 de cinco anos da rodada. O script cria uma pasta Diagnostico-* independente, abre o HTML e seleciona o ZIP. Funciona sem o DWX e sem enviar ordens.

O painel mostra os cenários contínuos. O bruto Bid mantém as operações do diário, com volumes e horários fixos. A conta sem custos em controles.csv recalcula entradas, saídas e dimensionamento. Os controles usam o spread-base salvo, exceto na rodada sem custos. O teste invertido troca a direção. Os sorteios preservam par, ano, hora, minuto e contagem de sinais por direção, com ATR da nova data. Não preservam o regime nem o número de operações executadas. Uma amostra pequena de sorteios serve apenas para exploração.

- operacoes.csv e segmentos.csv incluem também etapas progressivas. O mesmo sinal pode aparecer em várias bancas. Analise cada id separadamente. Em MFE e MAE, 1R corresponde a dois ATR antes do deslizamento. Na vela de saída intrabar só contam abertura e gatilho. Em colisão intrabar o stop tem prioridade. A recuperação observa as velas disponíveis nas 24 horas seguintes e fica vazia se não houver nenhuma.
- divergencias.csv lista falhas de gatilho, resultado ou sinal. Confira também reproduz na linha Original de controles.csv e igual em prefixos.csv. Dois cortes por par comparam sinais recalculados sem dados posteriores. Esses testes não eliminam todos os vieses. O fuso de cobertura.csv é uma hipótese. Verifique as sessões e mudanças de horário com o servidor.
- manifesto.json registra hashes e semente. Para validação futura, fixe as regras antes de observar dados a partir de janeiro de 2027. O diagnóstico termina em novembro de 2026.
- Se houver amostra elegível, copie o AutoxConferencia.mq5 gerado para MQL5/Experts, compile no MetaEditor e selecione no Testador do MT5 com EURUSD.sd, M5, de 01/12/2025 a 01/12/2026, cada tick baseado em ticks reais, sem otimização. Confira a cobertura dos ticks e compare o Diário com amostra_mt5.csv. O observador registra o primeiro preço com deslizamento simulado e compara o motivo e a vela do gatilho com limites fixos. Não testa execução de ordens nem valida toda a estratégia.

## Foco — DiDi no GBPUSD.sd e abertura de Londres

Na raiz do projeto use `caffeinate -i bash backend/paper/focus_mac.sh`. Para selecionar outra rodada, acrescente o caminho do MultiStrategy.zip entre aspas. O script lê os contratos e o fuso da rodada mais recente e os quatro históricos M5 de cinco anos na Mesa. Cria Foco-* com painel, contratos, cobertura de sinais, cenários e comparação em Foco.zip, sem conectar à corretora.

- DiDi usa GBPUSD.sd em M30, H1, H4 e D1. Londres usa o rompimento da primeira meia hora da sessão nos quatro pares em M30 com uma posição por vez. As regras anteriores de volatilidade, pausa, risco, custo e saída semanal permanecem. A referência usa alvo de 3R e stop de 2 ATR. As alternativas usam 4R no DiDi e 2R em Londres.
- As velas seguem o horário do servidor. M30 e H1 exigem todas as M5. H4 e D1 aceitam pelo menos 95% das barras para acomodar interrupções. Nesses dois tempos a entrada admite até 15 minutos de atraso após o fechamento. Sem execução retroativa. O filtro exclui spread estimado acima de 2,5 pips e bloqueia D1 à meia-noite. Compare a mesma regra sem filtro. O campo filtrados inclui stops estruturais inválidos.
- O stop estrutural usa a mínima ou máxima das cinco velas fechadas mais recentes, com folga de 0,25 ATR. Proteção usa o stop de 2 ATR e avança para a entrada após 1R e para +1R após 2R. Móvel inicia em 2 ATR e, após 1R, trava pelo menos 0,25R e acompanha o melhor preço a 1,5R. Os ajustes valem na M5 seguinte. Gaps e custos podem superar o risco planejado.
- São 540 configurações, cada uma em dois spreads e três períodos. O período completo vai de dezembro de 2021 a novembro de 2026. As duas janelas separadas reiniciam a banca em dezembro de 2021 e dezembro de 2024, com indicadores anteriores para aquecimento quando disponíveis. Nenhuma posição é transferida. A triagem exploratória exige 50 operações ou mais, retorno positivo e queda M5 até 10% em cada janela e spread. A seleção dos pares e alvos já usou esse histórico. Reserve dados futuros para avaliação inédita.

## Expansão — quatro pares e banca por sinal

Execute `caffeinate -i bash backend/paper/expansion_mac.sh` na raiz. O programa usa os quatro históricos de cinco anos e o MultiStrategy.zip mais recente. Para fixar contratos e fuso, acrescente o caminho do ZIP entre aspas. O programa abre um painel local e seleciona Expansao.zip na pasta Expansao-* da Mesa, dentro de Autoxtrade-M5. Este teste é offline e não envia ordens.

O painel compara o DiDi H1 por par, a carteira dos quatro pares, Londres M30 nos quatro pares e a combinação de ambos. Existe apenas uma posição por carteira. Em empate vale a ordem alfabética do par e depois DiDi antes de Londres. Os alvos do DiDi são 3R, 4R, 5R e 6R. O stop parte do extremo de cinco velas com folga de 0,25 ATR. O móvel protege 0,25R após 1R e acompanha a melhor cotação a 1,5R a partir da M5 seguinte. Na parcial, metade realiza 1R e o restante usa o móvel. São exigidos dois volumes mínimos e incrementos em pares. A combinação usa saídas fixas ou móveis do DiDi e sempre saída fixa em Londres com stop estrutural e alvo de 2R. O filtro de 2,5 pips vale para todas as entradas.

O filtro H4 ou D1 exige fechamento acima da média de 20 em alta nas últimas três barras para compra e o inverso para venda. H4+D1 exige ambos. Usa somente barras encerradas, com a tolerância de 95% do Foco. A referência de horário é o fuso arquivado. Os cenários MT5 reproduzem o contrato do arquivo. Unidade e Cent simulam mínimo e incremento de 1 e 10 unidades. Cent aplica um piso de 1,4 pip à estimativa do par e do horário. O estresse acrescenta 0,5 pip. Alavancagem, cotações, swaps e limites máximos vêm do modelo original. Os custos de outra instituição podem diferir. Nenhuma disponibilidade comercial é presumida.

A banca por sinal é o maior valor entre a margem inicial e a perda planejada no stop dividida pelo percentual de risco, considerando o volume mínimo permitido pela saída. O painel apresenta o menor valor, a mediana superior e o percentil 90. Esses valores precedem os conflitos, as pausas e a evolução do saldo. Gaps, swaps e custos imprevistos podem ampliar a perda.

As 3.276 configurações são exploratórias. As janelas do Foco reiniciam os saldos, com corte em dezembro de 2024. O teste conjunto de cinco anos é separado. O histórico já foi estudado. Um resultado positivo pode ser consequência de testar muitas opções.

### Janela futura

A partir de fevereiro de 2027, com o DWX da demo aberto, use `caffeinate -i bash backend/paper/expansion_mac.sh --future 1316651` e, opcionalmente, o mesmo caminho do MultiStrategy.zip. O programa pede apenas histórico ao DWX. Utiliza dezembro de 2026 como aquecimento adicional e avalia desde janeiro de 2027 até o último mês UTC encerrado. A banca é reiniciada em janeiro. O resultado é acumulado a cada nova execução. Não some rodadas sobrepostas. Guarde o commit, os contratos e a cobertura com hashes dos dados.

Como referência para acompanhamento futuro, fixe antes da coleta o DiDi GBPUSD H1, 4R, saída fixa, tendência Livre, R$ 200, risco 0,5%, contrato MT5. Compare separadamente a hipótese Cent. Mantenha as demais combinações exploratórias. A triagem exige ao menos 50 operações, retorno positivo e queda M5 até 10% nos dois spreads por janela avaliada. Se não houver operações, não há evidência de desempenho.

## Elite — pesquisa e acompanhamento em paralelo

Na raiz do projeto, execute `caffeinate -i bash backend/paper/elite_mac.sh`. O script usa contratos.csv e fuso do MultiStrategy.zip mais recente. Para indicar outra rodada, acrescente o caminho desse ZIP entre aspas. Precisa dos dois arquivos M5 de cinco anos de GBPUSD.sd e NZDUSD.sd na Mesa. Abre o relatório e seleciona Elite.zip na nova pasta Elite-* dentro de Autoxtrade-M5. Depois mantém a simulação local em http://127.0.0.1:8767/. Ctrl+C encerra somente o Elite. Use a opção inicial `--history` para gerar só o relatório ou `--live` para abrir só o monitor.

Deixe o monitor original da demo 1316651 ativo, com o DWX e o AutoxAgenda no MT5. O Elite lê os arquivos locais do monitor da porta 8766 e verifica o número da conta e as cotações. O arquivo de ordens não comprova o servidor, confira Conta Demo no terminal. O Elite não escreve comandos para o MT5. Se o horário do servidor divergir do fuso arquivado, confira o campo fuso de cobertura.csv do MultiStrategy. A simulação começa na próxima M5 depois da primeira sincronização e guarda o início em EliteDemo/1316651. Ao reiniciar, usa as velas e agendas disponíveis desde esse início. Preserve os arquivos do monitor principal e o mesmo contrato. Na falta de sincronização ou de cotações recentes o painel pausa. As cotações exibidas não substituem o modelo de custos de execução.

### Cenários

- DiDi H1 com stop estrutural de cinco velas e margem de 0,25 ATR. GBPUSD exige H4 alinhado e tem alvo fixo. NZDUSD usa stop móvel, com e sem confirmação H4. A dupla mantém uma posição por vez, com desempate alfabético. Os cenários com mínimo de 10 unidades mantêm os custos estimados dos pares e são hipotéticos.
- A referência usa alvo 4R e amplitude máxima de 1,5 vez a mediana das 48 velas anteriores, além dos filtros do Expansão. Ao cair 3% do pico realizado, a carteira reduz o risco por entrada de 0,5% para 0,25% até se recuperar acima do limite. A grade inclui risco fixo, alvos de 3R a 5R e limites de amplitude desligado, 1,25, 1,5 e 1,75.
- Notícias bloqueia novas entradas 30 minutos antes e depois de eventos de alto impacto ou o dia inteiro para horário incerto. Controle exige a mesma cobertura e ignora o veto de evento. Sem agenda ignora ambos e só aparece no histórico. Somente registros da agenda estritamente anteriores à entrada e de até 20 minutos são aceitos. Ausência de cobertura histórica impede avaliar o filtro. Consulte cobertura.csv. O modo demo acompanha Controle e Notícias em paralelo. O diário demo contém apenas encerradas. O painel também informa a posição aberta e a estimativa na abertura M5.
- O relatório tenta baixar do Banco Central a série SGS 4390 da Selic mensal, sem enviar dados da conta. Os fatores mensais são compostos em cada janela. Uma série incompleta ou indisponível deixa a comparação em branco. A referência é bruta, sem custos e tributos de um produto específico.

### Leitura do pacote

resultados.csv contém as simulações. diario.csv registra operações do cenário central em spread-base. O período completo e os dois subperíodos se sobrepõem, não some suas operações. Para cada configuração central com 30 operações ou mais, o Monte Carlo reamostra blocos circulares de cinco retornos realizados com reposição, em 2.000 trajetórias de igual comprimento. Semente 1316651. A queda simulada é de saldo realizado. O método não reexecuta o dimensionamento nem as travas nas trajetórias sorteadas.

correlacao.csv compara retornos mensais por data de saída, incluindo meses zerados. escolha.csv usa a menor correlação absoluta em dezembro de 2021 a novembro de 2024, exigindo 12 meses ativos em comum para cada alternativa, e relata o desempenho da dupla em dezembro de 2024 a novembro de 2026. O relatório exibe ambas as carteiras mesmo quando faltam dados para escolher. estabilidade.csv conta, entre 12 combinações de alvo e amplitude, quantas tiveram retorno positivo, queda M5 de até 10% e ao menos 50 operações em ambos os spreads. Os pares já foram escolhidos com esse histórico. Trate os resultados como exploratórios.

## MultiMercado V2 — metais, índices, cripto e sete pares

1. Mantenha a demo 1316651 conectada em USD. Execute na raiz `caffeinate -i bash backend/paper/markets_mac.sh`. O comando copia o fonte para MQL5/Scripts, guarda a versão local anterior se for diferente e espera uma exportação nova. O painel Elite pode continuar rodando em outro Terminal.
2. Abra o MetaEditor pelo botão IDE do MT5. Abra MQL5/Scripts/AutoxMultiMercado.mq5, compile e confira se há zero erros. Atualize a árvore do Navegador do MT5 e execute o script em um gráfico da demo. Use uma janela separada dos robôs existentes. Acompanhe a aba Experts. Não precisa autorizar negociação para o script.
3. O script pode exibir símbolos na Observação do Mercado. Lê cotações, contratos, estimativas de margem e históricos M30, sem enviar ordens. Espera um mercado com Bid e Ask válidos. Ele grava dados em MQL5/Files/AutoxMulti, separados por execução. O Terminal detecta done.txt, abre mercados.html e seleciona MultiMercadoV2.zip na pasta MultiMercadoV2-* da Mesa, dentro de Autoxtrade-M5.
4. Se o Terminal foi fechado, execute `bash backend/paper/markets_mac.sh --analisar` para reprocessar a última exportação completa. Para mudar a comissão em dólares por lote por operação completa, use por exemplo `AUTOX_FEE=7 bash backend/paper/markets_mac.sh --analisar`. Zero é uma hipótese. Use AUTOX_ZONE com o fuso do servidor se Europe/Athens estiver incorreto.

O exportador procura XAUUSD, XAGUSD, Nasdaq 100, S&P 500, Dow Jones, BTCUSD, ETHUSD, EURUSD, GBPUSD, AUDUSD, NZDUSD, USDJPY, USDCHF e USDCAD. Confira os nomes encontrados em cobertura.csv. Prefere .sd, .lv e o nome simples antes de .x ou variações Roll. Para corrigir nomes na janela de parâmetros, indique em Overrides os códigos reais separados por vírgula, como `NAS100=USTEC.sd,SP500=US500.sd`. Não troque o ativo subjacente. São aceitos símbolos Bid com negociação completa, sem data de expiração, com lucro em USD ou conversão direta para os três pares com USD na base. Séries parciais não passam na triagem. Se faltar histórico, confira o limite de barras, reinicie o terminal após alterá-lo e carregue a série em Ativos > Barras > M30.

### Método e limites

Os saldos iniciais independentes são R$ 100, 200, 500, 1.000, 2.000 e 5.000, com risco de 0,25%, 0,5% e 1% sobre o saldo realizado. Cada símbolo e regra admite uma posição por vez. O simulador respeita o lote e o incremento exportados. Estima o valor por variação com OrderCalcProfit e a margem com OrderCalcMargin nas condições da exportação, aumentando a estimativa de margem quando o preço excede o de referência. Para pares com USD na base, converte o resultado pelo preço de saída. Essas estimativas não reproduzem mudanças históricas de contrato, margem ou câmbio USD/BRL. O dólar é fixado em R$ 5. O spread estimado vem da barra anterior ou da cotação exportada. Estresse multiplica o spread por 1,5. O deslizamento é de um tick por lado.

Entradas usam a próxima abertura M30 após uma vela fechada, entre 06h e 19h59 do servidor. Tendência usa médias de 20 e 100 com novo cruzamento da curta. Rompimento exige extremo de 24 velas e ATR acima da mediana de 48 períodos. Retorno à média usa reentrada em dois desvios. Londres e Nova York usam o primeiro rompimento por fechamento nas duas horas após a primeira meia hora a partir de 08h e 09h30 locais, respectivamente. Regime usa o deslocamento absoluto de 20 velas dividido pela soma dos movimentos absolutos. Acima ou igual a 0,35 escolhe tendência, até 0,20 escolhe retorno à média e na faixa intermediária escolhe rompimento.

Stop de dois ATR de 14 velas, alvo de duas vezes o risco, prioridade ao stop em colisão intrabar, saída no fechamento da 12ª barra ou da primeira barra a partir das 20h. Pernoites inesperados invalidam a triagem. Dividendos, rolagem e custos de pernoite não são calculados. O diário detalha a referência de R$ 200 e risco de 0,5% em spread-base nos três modelos, no período completo e na janela futura quando disponível. As quedas são medidas em fechamentos M30 e podem subestimar perdas intrabar.

As janelas são dezembro de 2021 a novembro de 2024, dezembro de 2024 a novembro de 2026 e o conjunto completo. O painel exige pelo menos 450 barras mensais, sem lacunas de mais de seis dias, e em todas as janelas e spreads ao menos 50 operações, queda até 10% e retorno acima da Selic bruta composta da série 4390. O script reutiliza a série do Elite ou tenta baixá-la do Banco Central. Sem referência a triagem não aprova cenários. A partir de fevereiro de 2027, uma nova exportação inclui os meses encerrados desde janeiro de 2027 em futuro.csv quando disponíveis. Essa janela separada não participa da escolha histórica. Congele os parâmetros antes de examinar os dados futuros.

### Exportação e interpretação da V2

Feche a aba antiga do fonte no MetaEditor antes da atualização, abra a cópia atualizada pelo Finder e verifique a versão 2.00 antes de compilar. O comando padrão aguarda uma exportação V2. A opção `--analisar` também aceita os arquivos da V1 e preserva todas as limitações daquela coleta. Não recupera dados de ativos que ficaram de fora. O ZIP enviado para análise contém os resultados e contratos. As velas originais permanecem no Mac.

Para evitar arredondamento de valores pequenos, o exportador calcula margem e efeito de preço separadamente. Tenta lotes válidos a partir do mínimo e deslocamentos de vários ticks sem enviar ordens. Quando necessário, usa o valor de perda por tick informado pelo terminal em contratos com lucro em USD. Se a margem não puder ser estimada ou não houver valor por variação, o ativo fica fora da simulação. Veja os códigos em cobertura.csv e, em contratos.csv, a origem do fator, os volumes de cálculo e a variação testada. São estimativas lineares e podem diferir de margens progressivas ou custos efetivos.

- MT5 usa o contrato observado. Fracionado divide o lote mínimo e o incremento por 10. Cent divide ambos por 100. São hipóteses em lotes equivalentes com custos proporcionais. O nome Cent não indica que a corretora aceite esse tamanho nem implica que a simples denominação do saldo em centavos reduza o lote.
- capital.csv traz o menor valor e os percentis 50, 75 e 90 por regra, risco, modelo e spread. Usa o maior entre margem e risco em reais dividido pela fração de risco no lote mínimo. O cálculo usa os sinais elegíveis antes dos conflitos de posições e arredonda o capital para cima em centavos. Não considera a sequência de perdas nem permite inferir um valor seguro para depositar.
- ranking.csv seleciona uma regra por ativo em cada combinação de modelo, risco e banca, usando só o desenvolvimento. Exige cobertura, ausência de pernoites, 50 operações ou mais e queda até 10% nos dois spreads. Vence o maior retorno no pior spread, com desempate pelo nome. Na validação, só recebe posição quem mantém cobertura, ausência de pernoites e 50 operações nos dois spreads. A classificação usa o menor retorno da validação. Pode haver retornos negativos e posições que não passam na triagem mais rigorosa do painel.
- cenarios.csv contém 1.944 simulações por ativo com dados processáveis. resumo.csv consolida as três janelas nos dois spreads. Não some resultados de contas, modelos ou períodos sobrepostos. Revise o histórico parcial antes de interpretar qualquer resultado.
