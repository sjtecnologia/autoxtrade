#!/bin/bash
set -eu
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
echo "Analisando $archive"
for pair in AUDUSD.sd NZDUSD.sd EURUSD.sd GBPUSD.sd; do
    file="$root/$pair/${pair}_M5_5anos.txt"
    test -s "$file" || { echo "Histórico ausente em $file"; exit 1; }
done
src="$(mktemp -d "${TMPDIR:-/tmp}/autoxdiag-XXXXXX")"
trap 'rm -rf "$src"' EXIT
python3 - "$archive" "$src" <<'PY'
from pathlib import Path
from zipfile import ZipFile
import sys
with ZipFile(sys.argv[1]) as z:
    for name in ("contratos.csv","cobertura.csv","diario.csv","resultados.csv"):
        (Path(sys.argv[2])/name).write_bytes(z.read(name))
PY
dest="$(mktemp -d "$root/Diagnostico-XXXXXX")"
.venv-tools/bin/uv run --no-project --python 3.12 --with pandas==2.3.3 --with pandas-ta==0.4.71b0 python -m paper.diagnostic "$src" "$root" "$dest" --draws "${2:-10}"
(cd "$dest" && /usr/bin/zip -q Diagnostico.zip *.csv *.html *.json && if [ -f AutoxConferencia.mq5 ]; then /usr/bin/zip -q Diagnostico.zip AutoxConferencia.mq5; fi)
echo "$dest/Diagnostico.zip"
open "$dest/diagnostico.html"
open -R "$dest/Diagnostico.zip"
