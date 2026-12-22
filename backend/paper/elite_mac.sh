#!/bin/bash
set -e
mode=both
if [ "$1" = "--live" ] || [ "$1" = "--history" ]; then
    mode="$1"
    shift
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
if [ "$mode" != "--live" ]; then
for pair in NZDUSD.sd GBPUSD.sd; do
    file="$root/$pair/${pair}_M5_5anos.txt"
    test -s "$file" || { echo "Histórico ausente em $file"; exit 1; }
done
fi
dest="$(mktemp -d "$root/Elite-XXXXXX")"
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
elite_run() {
    .venv-tools/bin/uv run --no-project --python 3.12 --with pandas==2.3.3 --with pandas-ta==0.4.71b0 python -m paper.elite "$root" "$dest" --zone "$zone" "$@"
}
if [ "$mode" != "--live" ]; then
    elite_run
    (cd "$dest" && /usr/bin/zip -q Elite.zip *.csv elite.html && if [ -f selic.json ]; then /usr/bin/zip -q Elite.zip selic.json; fi)
    echo "$dest/Elite.zip"
    open "$dest/elite.html"
    open -R "$dest/Elite.zip"
fi
if [ "$mode" != "--history" ]; then
    echo "Painel de simulação em http://127.0.0.1:8767/ · Ctrl+C encerra apenas o Elite"
    elite_run --live
fi
