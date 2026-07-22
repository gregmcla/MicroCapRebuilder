#!/usr/bin/env bash
# Pre-market discovery scan — refreshes all active portfolio watchlists
# Scheduled: 6:30 AM ET, Monday–Friday via crontab
#
# NOTE: Mac sleeps at 11:30 PM daily. cron skips jobs while asleep and does NOT
# catch up. To reliably fire the 6:30 AM scan, add a scheduled wake (one-time
# admin command):
#   sudo pmset repeat wakeorpoweron MTWRF 06:25:00
# Without that, this script will only run when the Mac is already awake.
set -euo pipefail

DIR="$(cd "$(dirname "$0")/.." && pwd)"
LOG_DIR="$DIR/cron/logs"
LOG="$LOG_DIR/scan_$(date +%Y%m%d)_$$.log"
mkdir -p "$LOG_DIR"

log() { echo "[$(date '+%H:%M:%S')] $*" | tee -a "$LOG"; }

# Belt-and-suspenders: skip weekends
DOW=$(date +%u)
if [ "$DOW" -ge 6 ]; then
    log "Weekend detected -- skipping"
    exit 0
fi

# Overlap guard: prevent a second concurrent scan if the prior one is still running.
# mkdir is atomic on POSIX — if dir already exists, it fails instantly.
LOCKDIR="/tmp/mcr_scan.lock"
if ! mkdir "$LOCKDIR" 2>/dev/null; then
    log "Another scan is already running ($LOCKDIR exists) -- skipping this run"
    exit 0
fi
trap "rmdir '$LOCKDIR' 2>/dev/null || true" EXIT INT TERM

# Keep Mac awake for the duration of this script (no-op if already on AC power).
caffeinate -i &
CAFF_PID=$!
trap "kill $CAFF_PID 2>/dev/null || true; rmdir '$LOCKDIR' 2>/dev/null || true" EXIT INT TERM

log "=========================================="
log "PRE-MARKET SCAN START"
log "=========================================="

cd "$DIR"
source .venv/bin/activate
# Audit 0.3: cron inherits maxfiles=256; a 3000-ticker scan needs far more.
ulimit -n 8192 2>/dev/null || true
export DISABLE_SOCIAL=true

if [ -f .env ]; then
    set -a; source .env; set +a
fi

log "=== PRE-MARKET SCAN START ==="
# P1 (2026-07-05): one mcr call — serial per-portfolio scans inside,
# watchlist freshness stamped for the 9:35 analyze.
"$DIR/mcr" fetch --scan --scan-only >> "$LOG" 2>&1
RC=$?
log "=== SCAN COMPLETE (rc=$RC) ==="

# Telegram scan summary (non-fatal)
PORTFOLIOS=$(python3 scripts/list_portfolios.py 2>>"$LOG" || true)
if [ "$RC" -eq 0 ]; then
    python3 scripts/telegram_notifier.py scan-summary --ok "$(echo $PORTFOLIOS | tr '\n' ' ')" --failed "" >> "$LOG" 2>&1 || true
else
    python3 scripts/telegram_notifier.py scan-summary --ok "" --failed "$(echo $PORTFOLIOS | tr '\n' ' ')" >> "$LOG" 2>&1 || true
fi
exit $RC
