#!/bin/bash
set -eu
cd "$(dirname "$0")/.."
years="${1:-3}"
[[ "$years" =~ ^[345]$ ]] || exit 2
root="$HOME/Desktop/Autoxtrade-M5"
for pair in EURUSD.sd GBPUSD.sd AUDUSD.sd NZDUSD.sd; do
    file="$root/$pair/${pair}_M5_${years}anos.txt"
    test -s "$file" || { echo "Arquivo ausente em $file"; exit 1; }
done
spec="${2:-}"
if [ -z "$spec" ]; then
    spec="$(python3 - "$root" "$years" <<'PY'
from pathlib import Path
import sys
root=Path(sys.argv[1])
files=[p for p in root.glob('Laboratorio-*/contratos.csv') if p.is_file() and p.stat().st_size and (p.parent/'Laboratorio.zip').is_file()]
if not files:
    sys.exit("Indique o caminho de contratos.csv como segundo argumento.")
print(max(files,key=lambda p:p.stat().st_mtime))
PY
)"
fi
echo "Custos utilizados em $spec"
dest="$(mktemp -d "$root/Saidas-XXXXXX")"
.venv-tools/bin/uv run --no-project --python 3.12 --with pandas==2.3.3 --with pandas-ta==0.4.71b0 python -m paper.exits "$root" "$spec" "$dest" "$years"
cp "$spec" "$dest/contratos.csv"
(cd "$dest" && /usr/bin/zip -q Saidas.zip *.csv saidas.html)
echo "$dest/Saidas.zip"
open "$dest/saidas.html"
open -R "$dest/Saidas.zip"
