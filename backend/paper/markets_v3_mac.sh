#!/bin/bash
set -euo pipefail
cd "$(dirname "$0")/../../backend"
src="$HOME/Library/Application Support/net.metaquotes.wine.metatrader5/drive_c/Program Files/MetaTrader 5/MQL5/Files/AutoxMulti"
root="$HOME/Desktop/Autoxtrade-M5"
mkdir -p "$root"
dest="$(mktemp -d "$root/MultiMercadoV3-XXXXXX")"
cache=()
for file in "$root"/MultiMercadoV2-*/selic.json; do
    if [ -s "$file" ]; then cache=(--cache "$file"); break; fi
done
.venv-tools/bin/uv run --no-project --python 3.12 --with pandas==2.3.3 --with pandas-ta==0.4.71b0 --with numba==0.61.2 python -m paper.markets_v3 "$src" "$dest" --fee "${AUTOX_FEE:-0}" --zone "${AUTOX_ZONE:-Europe/Athens}" ${cache[@]+"${cache[@]}"}
cd "$dest"
files=(*.csv painel.html)
if [ -s selic.json ]; then files+=(selic.json); fi
/usr/bin/zip -q MultiMercadoV3.zip "${files[@]}"
echo "$dest/MultiMercadoV3.zip"
open painel.html
open -R "$dest/MultiMercadoV3.zip"
