#!/bin/bash
set -eu
cd "$(dirname "$0")/../.."
experts="$HOME/Library/Application Support/net.metaquotes.wine.metatrader5/drive_c/Program Files/MetaTrader 5/MQL5/Experts"
test -d "$experts" || { echo "Pasta Experts do MT5 não localizada"; exit 1; }
file="$experts/AutoxAgenda.mq5"
if [ -e "$file" ] && ! cmp -s mt5/AutoxAgenda.mq5 "$file"; then
    echo "Já existe outra versão de AutoxAgenda.mq5. Arquivo preservado."
    exit 1
fi
cp -n mt5/AutoxAgenda.mq5 "$file"
open -R "$file"
