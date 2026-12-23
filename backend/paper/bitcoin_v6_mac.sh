#!/bin/bash
set -euo pipefail
cd "$(dirname "$0")/../../backend"
root="$HOME/Desktop/Autoxtrade-M5"
src="$HOME/Library/Application Support/net.metaquotes.wine.metatrader5/drive_c/Program Files/MetaTrader 5/MQL5/Files/AutoxBTC5"
batch="$(python3 - "$src" <<'PY'
import sys
from pathlib import Path
for p in sorted(Path(sys.argv[1]).glob("1316651_*/done.txt"),key=lambda p:p.stat().st_mtime,reverse=True):
    if p.read_bytes().strip()==b"1316651" and all((p.parent/f).is_file() for f in ["BTCUSD.csv","contracts.csv"]):
        print(p.parent)
        break
else:
    sys.exit("Exportação M5 ausente. Execute AutoxBitcoinV5 na conta demo 1316651.")
PY
)"
mkdir -p "$root"
dest="$(mktemp -d "$root/BitcoinV6-XXXXXX")"
echo "Exportação V5 em $batch"
echo "Resultados em $dest"
.venv-tools/bin/uv run --no-project --python 3.12 --with pandas==2.3.3 --with pandas-ta==0.4.71b0 --with numba==0.61.2 python -m paper.bitcoin_v6 "$batch" "$dest" --fee "${AUTOX_FEE:-0}"
cd "$dest"
/usr/bin/zip -q BitcoinV6.zip *.csv painel.html
echo "$dest/BitcoinV6.zip"
open painel.html
open -R "$dest/BitcoinV6.zip"
