#!/bin/bash
# Run from the backend directory of the user's existing Autoxtrade checkout.
set -eu
cd "$(dirname "$0")/.."
demo="${1:?Informe o login da conta demo}"
symbol="${2:-EURUSD}"
archive="$HOME/Desktop/Autoxtrade-M5"
python3 -m paper.collect_eurusd --demo "$demo" --symbol "$symbol"
if [ "$symbol" != EURUSD ]; then
    archive="$archive/$symbol"
fi
.venv-tools/bin/uv run --no-project --python 3.12 --with 'pandas==2.3.3' --with 'pandas-ta==0.4.71b0' python -m paper.eurusd_lab "$archive/${symbol}_M5_anual.txt" --symbol "$symbol" --annual --out "$archive/resultado_anual.csv"
open -R "$archive/resultado_anual.csv"
