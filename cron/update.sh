#!/usr/bin/env bash
# Position update + factor learning — runs at noon and post-close
# Scheduled: 12:00 PM ET and 4:15 PM ET, Monday–Friday via crontab
# P1 (2026-07-05): books update is one `mcr fetch --books-only` call
# (portfolio-locked, backup-aware). factor_learning + Telegram snapshot kept.
set -euo pipefail

DIR="$(cd "$(dirname "$0")/.." && pwd)"
LOG_DIR="$DIR/cron/logs"
LOG="$LOG_DIR/update_$(date +%Y%m%d)_$$.log"
mkdir -p "$LOG_DIR"
log() { echo "[$(date '+%H:%M:%S')] $*" | tee -a "$LOG"; }

log "=== POSITION UPDATE START ==="
"$DIR/mcr" fetch --books-only >> "$LOG" 2>&1 || log "mcr fetch reported errors (see log)"

cd "$DIR"
source .venv/bin/activate
if [ -f .env ]; then set -a; source .env; set +a; fi
export DISABLE_SOCIAL=true

PORTFOLIOS=$(python3 scripts/list_portfolios.py 2>>"$LOG")
for PORTFOLIO in $PORTFOLIOS; do
    # factor_learning is non-fatal (needs >= 5 completed trades)
    python3 scripts/factor_learning.py --portfolio "$PORTFOLIO" >> "$LOG" 2>&1 || true
done

log "=== UPDATE COMPLETE ==="
python3 scripts/telegram_notifier.py update-snapshot \
    --ok "$(echo $PORTFOLIOS | tr '\n' ' ')" --failed "" >> "$LOG" 2>&1 || true
