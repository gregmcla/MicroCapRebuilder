#!/usr/bin/env bash
# Replay only genuinely missed maintenance after sleep/startup. Never analyzes
# and never trades. scripts/maintenance_catchup.py owns the advisory lock and
# derives due work from durable production artifacts.
set -u

DIR="$(cd "$(dirname "$0")/.." && pwd)"
LOG="$DIR/cron/logs/maintenance_catchup.log"
mkdir -p "$(dirname "$LOG")"

cd "$DIR"
source .venv/bin/activate
if [ -f .env ]; then set -a; source .env; set +a; fi
export DISABLE_SOCIAL=true

python3 scripts/maintenance_catchup.py >> "$LOG" 2>&1
