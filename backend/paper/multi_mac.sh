#!/bin/bash
set -eu
cd "$(dirname "$0")/.."
root="$HOME/Desktop/Autoxtrade-M5"
zone="${1:-Europe/Athens}"
spec="${2:-}"
for pair in AUDUSD.sd NZDUSD.sd EURUSD.sd GBPUSD.sd; do
    file="$root/$pair/${pair}_M5_5anos.txt"
    test -s "$file" || { echo "Histórico de cinco anos ausente em $file"; exit 1; }
done
if [ -z "$spec" ]; then
    spec="$(python3 - "$root" <<'PY'
from pathlib import Path
import sys
for prefix in ("Pacifico","Laboratorio"):
    files=[p for p in Path(sys.argv[1]).glob(prefix+"-*/contratos.csv")
           if p.is_file() and p.stat().st_size and (p.parent/(prefix+".zip")).is_file()]
    if files:
        print(max(files,key=lambda p:p.stat().st_mtime))
        break
else:
    sys.exit("Indique o fuso do servidor e o caminho de contratos.csv após o comando.")
PY
)"
fi
echo "Fuso assumido para os horários do MT5: $zone"
echo "Contratos: $spec"
dest="$(mktemp -d "$root/MultiStrategy-XXXXXX")"
cp "$spec" "$dest/contratos.csv"
.venv-tools/bin/uv run --no-project --python 3.12 --with pandas==2.3.3 --with pandas-ta==0.4.71b0 python -m paper.multi "$root" "$dest/contratos.csv" "$dest" --zone "$zone"
(cd "$dest" && /usr/bin/zip -q MultiStrategy.zip *.csv multi.html)
echo "$dest/MultiStrategy.zip"
open "$dest/multi.html"
open -R "$dest/MultiStrategy.zip"
