#!/bin/bash
set -eu
cd "$(dirname "$0")/../.."
experts="$HOME/Library/Application Support/net.metaquotes.wine.metatrader5/drive_c/Program Files/MetaTrader 5/MQL5/Experts"
test -d "$experts" || { echo "Pasta Experts do MT5 não localizada"; exit 1; }
file="$experts/AutoxAgenda.mq5"
if [ -e "$file" ] && ! cmp -s mt5/AutoxAgenda.mq5 "$file"; then
    backup="$(mktemp "$experts/AutoxAgenda-anterior.XXXXXX")"
    cp "$file" "$backup"
    echo "Versão anterior copiada para $backup"
fi
cp mt5/AutoxAgenda.mq5 "$file"
open -R "$file"
