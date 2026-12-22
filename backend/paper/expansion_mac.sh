#!/bin/bash
set -e
future=()
if [ "$1" = "--future" ]; then
    [[ "$2" =~ ^[1-9][0-9]*$ ]] || { echo "Informe o login demo"; exit 1; }
    future=(--future "$2")
    shift 2
fi
root="$HOME/Desktop/Autoxtrade-M5"
archive="${1:-}"
if [ -z "$archive" ]; then
    archive="$(python3 - "$root" <<'PY'
from pathlib import Path
import sys
files=list(Path(sys.argv[1]).glob("MultiStrategy-*/MultiStrategy.zip"))
if not files:
    sys.exit("Informe o caminho do MultiStrategy.zip após o comando.")
print(max(files,key=lambda p:p.stat().st_mtime))
PY
)"
fi
case "$archive" in /*) ;; *) archive="$PWD/$archive" ;; esac
cd "$(dirname "$0")/.."
for pair in AUDUSD.sd NZDUSD.sd EURUSD.sd GBPUSD.sd; do
    file="$root/$pair/${pair}_M5_5anos.txt"
    test -s "$file" || { echo "Histórico ausente em $file"; exit 1; }
done
dest="$(mktemp -d "$root/Expansao-XXXXXX")"
echo "Contratos e fuso de $archive"
zone="$(python3 - "$archive" "$dest" <<'PY'
import csv,io,sys,zipfile
from pathlib import Path
with zipfile.ZipFile(sys.argv[1]) as z:
    rows=list(csv.DictReader(io.StringIO(z.read("cobertura.csv").decode("utf-8-sig")),delimiter=";"))
    zones={r["fuso"] for r in rows}
    if len(zones)!=1:
        sys.exit("Confira o fuso do MultiStrategy.")
    (Path(sys.argv[2])/"contratos.csv").write_bytes(z.read("contratos.csv"))
    print(zones.pop())
PY
)"
.venv-tools/bin/uv run --no-project --python 3.12 --with pandas==2.3.3 --with pandas-ta==0.4.71b0 python -m paper.expansion "$root" "$dest" --zone "$zone" "${future[@]}"
(cd "$dest" && /usr/bin/zip -q Expansao.zip *.csv expansao.html)
echo "$dest/Expansao.zip"
open "$dest/expansao.html"
open -R "$dest/Expansao.zip"
