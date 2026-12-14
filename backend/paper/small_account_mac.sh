#!/bin/bash
# Leitura local do histórico existente. A coleta DWX é um comando separado.
set -eu
cd "$(dirname "$0")/.."
archive="$HOME/Desktop/Autoxtrade-M5/EURUSD.sd"
history="$archive/EURUSD.sd_M5_anual.txt"
if [ ! -f "$history" ]; then
    echo "Histórico ausente em $history"
    exit 1
fi
output="$(mktemp -d "$archive/Estudo-XXXXXX")"
.venv-tools/bin/uv run --no-project --python 3.12 --with 'pandas==2.3.3' --with 'pandas-ta==0.4.71b0' python -m paper.small_account "$history" --out "$output" "$@"
open -R "$output/resumo.csv"
