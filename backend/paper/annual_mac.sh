#!/bin/bash
set -eu
cd "$(dirname "$0")/.."
login="${1:?Informe a conta de demonstração}"
[[ "$login" =~ ^[0-9]+$ ]] || exit 2
root="$HOME/Desktop/Autoxtrade-M5"
files=()
pending=()
for symbol in EURUSD.sd GBPUSD.sd AUDUSD.sd NZDUSD.sd; do
    echo "Histórico de $symbol"
    python3 -m paper.collect_eurusd --demo "$login" --symbol "$symbol" || {
        code=$?
        if [ "$code" != 3 ]; then exit "$code"; fi
        pending+=("$symbol")
        continue
    }
    files+=("$root/$symbol/${symbol}_M5_anual.txt")
done
if [ "${#pending[@]}" -gt 0 ]; then
    echo "Coleta parcial. Repita o comando para completar ${pending[*]}. Nenhum resultado parcial foi publicado."
    exit 3
fi
dest="$(mktemp -d "$root/Comparacao-XXXXXX")"
for extra in 0 0.5; do
    .venv-tools/bin/uv run --no-project --python 3.12 --with 'pandas==2.3.3' --with 'pandas-ta==0.4.71b0' python -m paper.annual "${files[@]}" --out "$dest/spread-adicional-$extra" --extra "$extra"
done
(cd "$dest" && /usr/bin/zip -q "Resultados.zip" spread-*/*.csv)
open -R "$dest/Resultados.zip"
