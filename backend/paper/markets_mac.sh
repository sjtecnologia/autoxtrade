#!/bin/bash
set -e
cd "$(dirname "$0")/../.."
base="$HOME/Library/Application Support/net.metaquotes.wine.metatrader5/drive_c/Program Files/MetaTrader 5/MQL5"
root="$HOME/Desktop/Autoxtrade-M5"
src="$base/Files/AutoxMulti"
mode="${1:-auto}"
if [ "$mode" != "--analisar" ]; then
    test -d "$base/Experts" || { echo "Confira a instalação do MT5"; exit 1; }
    mkdir -p "$base/Scripts"
    file="$base/Scripts/AutoxMultiMercado.mq5"
    if [ -f "$file" ] && ! cmp -s "$file" mt5/AutoxMultiMercado.mq5; then
        backup="$(mktemp "$base/Scripts/AutoxMulti-anterior.XXXXXX")"
        cp "$file" "$backup"
        echo "Versão anterior em $backup"
    fi
    cp mt5/AutoxMultiMercado.mq5 "$file"
    echo "No MetaEditor, abra Scripts > AutoxMultiMercado.mq5 e compile."
    echo "No MT5 demo 1316651, execute Scripts > AutoxMultiMercado em um gráfico."
    echo "Aguardando uma nova exportação. Para analisar depois use --analisar."
    open -R "$file"
fi
mkdir -p "$root"
batch="$(python3 - "$src" "$mode" "$base/Scripts/AutoxMultiMercado.mq5" <<'PY'
import sys,time
from pathlib import Path
parent,mode,source=sys.argv[1:]
after=0 if mode=="--analisar" else Path(source).stat().st_mtime
while True:
    files=[p for p in Path(parent).glob("1316651_*/done.txt")
           if p.stat().st_mtime>=after and p.read_bytes().strip()==b"1316651"]
    if files:
        print(max(files,key=lambda p:p.stat().st_mtime).parent)
        break
    if mode=="--analisar":
        sys.exit("Nenhuma exportação concluída para a demo.")
    time.sleep(3)
PY
)"
dest="$(mktemp -d "$root/MultiMercado-XXXXXX")"
echo "Dados em $batch"
cd backend
cache=()
if [ "$(date +%Y%m)" -lt 202702 ]; then
    for rates in "$root"/Elite-*/selic.json; do
        if [ -s "$rates" ]; then
            cache=(--cache "$rates")
            break
        fi
    done
fi
.venv-tools/bin/uv run --no-project --python 3.12 --with pandas==2.3.3 --with pandas-ta==0.4.71b0 python -m paper.markets "$batch" "$dest" --fee "${AUTOX_FEE:-0}" --zone "${AUTOX_ZONE:-Europe/Athens}" "${cache[@]}"
(cd "$dest" && /usr/bin/zip -q MultiMercado.zip *.csv mercados.html && if [ -f selic.json ]; then /usr/bin/zip -q MultiMercado.zip selic.json; fi)
echo "$dest/MultiMercado.zip"
open "$dest/mercados.html"
open -R "$dest/MultiMercado.zip"
