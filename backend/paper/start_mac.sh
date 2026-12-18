#!/bin/bash
set -eu
cd "$(dirname "$0")/.."
login="${1:?Informe a conta de demonstração}"
[[ "$login" =~ ^[0-9]+$ ]] || exit 2
if [ "${2:-}" = "--remove" ]; then
  python3 -m paper.mac_service "$login" --remove
  exit
fi
.venv-tools/bin/uv run --no-project --python 3.12 --with 'pandas==2.3.3' --with 'pandas-ta==0.4.71b0' python -c 'import paper.demo_monitor'
python3 -m paper.mac_service "$login"
