#!/usr/bin/env bash
# Market-open analyze — AI allocation dry run; proposals wait in the dashboard for approval
# Scheduled: 9:35 AM ET, Monday–Friday via crontab
# Execution is triggered by the operator approving in the dashboard (or `mcr approve`).
#
# P1 (2026-07-05): body is now one `mcr` call. Stale-watchlist self-heal, the
# analyze lock, freshness stamping, and slot writes all live in
# scripts/analysis_service.py — shared with the dashboard/CLI, no API needed.
#
# NOTE: Mac sleeps at 11:30 PM daily. To fire this reliably:
#   sudo pmset repeat wakeorpoweron MTWRF 06:25:00
set -euo pipefail

DIR="$(cd "$(dirname "$0")/.." && pwd)"
LOG_DIR="$DIR/cron/logs"
LOG="$LOG_DIR/analyze_$(date +%Y%m%d)_$$.log"
mkdir -p "$LOG_DIR"
log() { echo "[$(date '+%H:%M:%S')] $*" | tee -a "$LOG"; }

# Belt-and-suspenders: skip weekends
DOW=$(date +%u)
if [ "$DOW" -ge 6 ]; then
    log "Weekend detected -- skipping"
    exit 0
fi

# Overlap guard (the per-portfolio analyze lock also protects; this just
# avoids even starting a second full sweep)
LOCKDIR="/tmp/mcr_analyze.lock"
if ! mkdir "$LOCKDIR" 2>/dev/null; then
    log "Another analyze is already running -- skipping"
    exit 0
fi
caffeinate -i &
CAFF_PID=$!
trap "kill $CAFF_PID 2>/dev/null || true; rmdir '$LOCKDIR' 2>/dev/null || true" EXIT INT TERM

log "=== MARKET-OPEN ANALYZE START ==="
"$DIR/mcr" analyze --all >> "$LOG" 2>&1
RC=$?
log "=== ANALYZE COMPLETE (rc=$RC) ==="
exit $RC
