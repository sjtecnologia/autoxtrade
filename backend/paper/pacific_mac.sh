#!/bin/bash
set -eu
cd "$(dirname "$0")/.."
login="${1:?Informe o login demo}"
years="${2:-5}"
[[ "$login" =~ ^[0-9]+$ && "$years" =~ ^[345]$ ]] || exit 2
root="$HOME/Desktop/Autoxtrade-M5"
spec="${3:-}"
if [ -z "$spec" ]; then
    spec="$(python3 - "$root" <<'PY'
import sys
from pathlib import Path
files=[f for f in Path(sys.argv[1]).glob('Laboratorio-*/contratos.csv')
       if f.is_file() and f.stat().st_size and (f.parent/'Laboratorio.zip').is_file()]
if not files:
    sys.exit('Indique o caminho de contratos.csv como terceiro argumento.')
print(max(files,key=lambda f:f.stat().st_mtime))
PY
)"
fi
echo "Custos anteriores em $spec"
uv=(.venv-tools/bin/uv run --no-project --python 3.12 --with pandas==2.3.3 --with pandas-ta==0.4.71b0 python)
"${uv[@]}" -m paper.lab "$spec" --check
for symbol in AUDUSD.sd NZDUSD.sd EURUSD.sd GBPUSD.sd; do
    file="$root/$symbol/${symbol}_M5_${years}anos.txt"
    if [ ! -s "$file" ]; then
        echo "Coletando meses ausentes de $symbol. Mantenha o DWX na demo."
        python3 -m paper.collect_eurusd --demo "$login" --symbol "$symbol" --years "$years" --stop-on-missing || {
            echo "Histórico incompleto. Meses anteriores preservados. Repita para retomar ou use 3 anos."
            exit 3
        }
    fi
done
dest="$(mktemp -d "$root/Pacifico-XXXXXX")"
cp "$spec" "$dest/contratos.csv"
"${uv[@]}" -m paper.pacific "$root" "$dest/contratos.csv" "$dest" "$years"
(cd "$dest" && /usr/bin/zip -q Pacifico.zip *.csv pacifico.html)
echo "$dest/Pacifico.zip"
open "$dest/pacifico.html"
open -R "$dest/Pacifico.zip"
