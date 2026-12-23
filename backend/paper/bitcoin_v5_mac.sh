#!/bin/bash
set -euo pipefail
cd "$(dirname "$0")/../.."
base="$HOME/Library/Application Support/net.metaquotes.wine.metatrader5/drive_c/Program Files/MetaTrader 5/MQL5"
root="$HOME/Desktop/Autoxtrade-M5"
mode="${1:-nova}"
src="$base/Files/AutoxBTC5"
file="$base/Scripts/AutoxBitcoinV5.mq5"
test -d "$base/Files" || { echo "Confira a instalação do MT5"; exit 1; }
mkdir -p "$root"
if [[ "$mode" != --analisar ]]; then
    mkdir -p "$base/Scripts"
    if [[ -e "$file" ]] && ! cmp -s "$file" mt5/AutoxBitcoinV5.mq5; then
        backup="$(mktemp "$base/Scripts/AutoxBTC5-anterior.XXXXXX")"
        cp "$file" "$backup"
        echo "Cópia anterior em $backup"
    fi
    cp mt5/AutoxBitcoinV5.mq5 "$file"
    echo "Compile Scripts > AutoxBitcoinV5.mq5 (5.01) e execute no MT5 demo 1316651."
    echo "Aguardando exportação. Para reutilizar depois, acrescente --analisar."
    open -R "$file"
fi
batch="$(python3 - "$src" "$mode" "$file" <<'PY'
import sys,time
from pathlib import Path
root,mode,script=sys.argv[1:]
after=0 if mode=="--analisar" else Path(script).stat().st_mtime
while True:
    done=[p for p in Path(root).glob("1316651_*/done.txt")
          if p.stat().st_mtime>=after and p.read_bytes().strip()==b"1316651"]
    if done:
        print(max(done,key=lambda p:p.stat().st_mtime).parent)
        break
    if not after:
        sys.exit("Nenhuma exportação V5 concluída.")
    time.sleep(3)
PY
)"
echo "Dados em $batch"
cd backend
dest="$(mktemp -d "$root/BitcoinV5-XXXXXX")"
cache=()
for file in "$root"/MultiMercadoV4-*/selic.json "$root"/MultiMercadoV3-*/selic.json "$root"/MultiMercadoV2-*/selic.json; do
    if [ -s "$file" ]; then cache=(--cache "$file"); break; fi
done
status=0
.venv-tools/bin/uv run --no-project --python 3.12 --with pandas==2.3.3 --with pandas-ta==0.4.71b0 --with numba==0.61.2 python -m paper.bitcoin_v5 "$batch" "$dest" --fee "${AUTOX_FEE:-0}" ${cache[@]+"${cache[@]}"} || status=$?
if [[ "$status" == 42 ]]; then
    cd "$dest"
    /usr/bin/zip -q DiagnosticoBTC5.zip meses.csv lacunas.csv cobertura.csv
    echo "Envie este diagnóstico: $dest/DiagnosticoBTC5.zip"
    open -R "$dest/DiagnosticoBTC5.zip"
    exit 42
fi
if [[ "$status" != 0 ]]; then exit "$status"; fi
cd "$dest"
files=(*.csv painel.html)
if [ -s selic.json ]; then files+=(selic.json); fi
/usr/bin/zip -q BitcoinV5.zip "${files[@]}"
echo "$dest/BitcoinV5.zip"
open painel.html
open -R "$dest/BitcoinV5.zip"
