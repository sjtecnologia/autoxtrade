#!/bin/bash
set -eu
cd "$(dirname "$0")/.."
login="${1:?Informe a demo}"
years="${2:-3}"
[[ "$login" =~ ^[0-9]+$ && "$years" =~ ^[345]$ ]] || exit 2
mt="$HOME/Library/Application Support/net.metaquotes.wine.metatrader5/drive_c/Program Files/MetaTrader 5/MQL5"
root="$HOME/Desktop/Autoxtrade-M5"
spec="$mt/Files/DWX/AutoxCustos_${login}.csv"
src="$mt/Scripts/AutoxCustos.mq5"
test -d "$mt/Scripts" || { echo "Confira a pasta MQL5 do MT5"; exit 1; }
if ! cmp -s ../mt5/AutoxCustos.mq5 "$src"; then
    if test -e "$src"; then cp "$src" "$(mktemp "$src.anterior.XXXXXX")"; fi
    cp ../mt5/AutoxCustos.mq5 "$src"
fi
if ! test -s "$spec" || test "$src" -nt "$spec" || ! find "$spec" -mtime -1 | grep -q .; then
    open -R "$src"
    echo "Compile AutoxCustos.mq5 com F7 e execute em Scripts no MT5 demo. Depois repita este comando."
    exit 1
fi
uv=(.venv-tools/bin/uv run --no-project --python 3.12 --with pandas==2.3.3 --with pandas-ta==0.4.71b0 python -m paper.lab)
"${uv[@]}" "$spec" --check
for symbol in EURUSD.sd GBPUSD.sd AUDUSD.sd NZDUSD.sd; do
    python3 -m paper.collect_eurusd --demo "$login" --symbol "$symbol" --years "$years"
done
dest="$(mktemp -d "$root/Laboratorio-XXXXXX")"
"${uv[@]}" "$spec" --years "$years" --root "$root" --out "$dest"
(cd "$dest" && /usr/bin/zip -q Laboratorio.zip *.csv painel.html)
open "$dest/painel.html"
open -R "$dest/Laboratorio.zip"
