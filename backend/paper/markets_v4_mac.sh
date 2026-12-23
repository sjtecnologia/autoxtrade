#!/bin/bash
set -euo pipefail
cd "$(dirname "$0")/../.."
base="$HOME/Library/Application Support/net.metaquotes.wine.metatrader5/drive_c/Program Files/MetaTrader 5/MQL5"
root="$HOME/Desktop/Autoxtrade-M5"
mode="${1:-nova}"
src="$base/Files/AutoxV4"
file="$base/Scripts/AutoxMercadosV4.mq5"
test -d "$base/Files" || { echo "Confira a instalação do MT5"; exit 1; }
mkdir -p "$root"
if [[ "$mode" != --analisar ]]; then
    mkdir -p "$base/Scripts"
    if [[ -e "$file" ]] && ! cmp -s "$file" mt5/AutoxMercadosV4.mq5; then
        backup="$(mktemp "$base/Scripts/AutoxV4-anterior.XXXXXX")"
        cp "$file" "$backup"
        echo "Cópia anterior em $backup"
    fi
    cp mt5/AutoxMercadosV4.mq5 "$file"
    echo "Compile Scripts > AutoxMercadosV4.mq5 (4.00) e execute no MT5 demo 1316651."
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
        sys.exit("Nenhuma exportação V4 concluída.")
    time.sleep(3)
PY
)"
echo "Dados em $batch"
cd backend
dest="$(mktemp -d "$root/MultiMercadoV4-XXXXXX")"
cache=()
for file in "$root"/MultiMercadoV3-*/selic.json "$root"/MultiMercadoV2-*/selic.json; do
    if [ -s "$file" ]; then cache=(--cache "$file"); break; fi
done
.venv-tools/bin/uv run --no-project --python 3.12 --with pandas==2.3.3 --with pandas-ta==0.4.71b0 --with numba==0.61.2 python -m paper.markets_v4 "$batch" "$dest" --fee "${AUTOX_FEE:-0}" --zone "${AUTOX_ZONE:-Europe/Athens}" ${cache[@]+"${cache[@]}"}
cd "$dest"
files=(*.csv painel.html)
if [ -s selic.json ]; then files+=(selic.json); fi
/usr/bin/zip -q MultiMercadoV4.zip "${files[@]}"
echo "$dest/MultiMercadoV4.zip"
open painel.html
open -R "$dest/MultiMercadoV4.zip"
