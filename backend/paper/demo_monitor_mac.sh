#!/bin/bash
set -eu
cd "$(dirname "$0")/.."
.venv-tools/bin/uv run --no-project --python 3.12 --with 'pandas==2.3.3' --with 'pandas-ta==0.4.71b0' python -m paper.demo_monitor "$@"
