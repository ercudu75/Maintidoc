#!/bin/sh
set -eu

cd "$(CDPATH='' cd -- "$(dirname -- "$0")/.." && pwd)"
port="${MAINTIDOC_UI_PORT:-8501}"
uv run --locked --no-dev --extra audio python scripts/check_phase7_ready.py
exec uv run --locked --no-dev --extra audio streamlit run app.py \
  --server.headless true --server.address 127.0.0.1 --server.port "$port"
