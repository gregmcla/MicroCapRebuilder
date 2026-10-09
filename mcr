#!/usr/bin/env bash
# mcr — MicroCapRebuilder command surface (P1, manual-first).
# Thin shim: repo-rooted, venv python, loads .env, delegates to scripts/mcr.py.
set -euo pipefail
DIR="$(cd "$(dirname "$0")" && pwd)"
cd "$DIR"
if [ "${MCR_PRIVATE_HOSTED:-0}" = "1" ]; then
    exec "$DIR/.venv/bin/python" "$DIR/deploy/private-hosted/hostctl.py" run cli "$@"
fi
if [ -f .env ]; then set -a; source .env; set +a; fi
export DISABLE_SOCIAL="${DISABLE_SOCIAL:-true}"
exec "$DIR/.venv/bin/python" scripts/mcr.py "$@"
