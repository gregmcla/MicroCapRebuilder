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
TARGETS=("$@")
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

# Shared market-data guard: scans and nightly ingestion both hit Yahoo and
# mutate the same bar caches.  Running them together causes bulk timeouts and
# per-ticker fallback storms, so they intentionally serialize on ONE lock.
# The catch-up supervisor retries deferred work after the owner finishes.
LOCKDIR="${MCR_MARKET_DATA_LOCKDIR:-/tmp/mcr_market_data.lock}"
source "$DIR/cron/lockdir.sh"
if mcr_acquire_lockdir "$LOCKDIR" "market-data job" 3600; then
    log "$MCR_LOCK_MESSAGE"
else
    LOCK_RC=$?
    log "$MCR_LOCK_MESSAGE"
    exit "$LOCK_RC"
fi
trap "mcr_release_lockdir '$LOCKDIR' '$$'" EXIT INT TERM

# Keep Mac awake for the duration of this script (no-op if already on AC power).
CAFF_PID=""
if command -v caffeinate >/dev/null 2>&1; then
    caffeinate -i &
    CAFF_PID=$!
fi
trap "kill $CAFF_PID 2>/dev/null || true; mcr_release_lockdir '$LOCKDIR' '$$'" EXIT INT TERM

log "=========================================="
log "PRE-MARKET SCAN START"
log "=========================================="

cd "$DIR"
source .venv/bin/activate
# Audit 0.3: cron inherits maxfiles=256; a 3000-ticker scan needs far more.
ulimit -n 8192 2>/dev/null || true
if [ -f .env ]; then
    set -a; source .env; set +a
fi
unset DISABLE_SOCIAL

log "=== PRE-MARKET SCAN START ==="
# P1 (2026-07-05): one mcr call — serial per-portfolio scans inside,
# watchlist freshness stamped for the 9:35 analyze.
set +e
RC=0
OK_TARGETS=""
FAILED_TARGETS=""
DEGRADED_TARGETS=""
# `mcr fetch` exits 3 when a scan ran to completion but was flagged degraded:
# the prior board is kept and the reasons are in scan health. That is a
# warning, not a job failure -- otherwise one known-degraded desk fails the
# scheduled scan unit every day (2026-10-22, MAX2). Real failures still fail.
EXIT_SCAN_DEGRADED=3
if [ "${#TARGETS[@]}" -gt 0 ]; then
    # Catch-up passes only the stale desks.  The scheduled 6:30 invocation has
    # no arguments and retains the intentional fleet-wide scan below.
    for portfolio_id in "${TARGETS[@]}"; do
        "$DIR/mcr" fetch --portfolio "$portfolio_id" --scan --scan-only >> "$LOG" 2>&1
        ONE_RC=$?
        if [ "$ONE_RC" -eq 0 ]; then
            OK_TARGETS="${OK_TARGETS}${OK_TARGETS:+ }${portfolio_id}"
        elif [ "$ONE_RC" -eq "$EXIT_SCAN_DEGRADED" ]; then
            DEGRADED_TARGETS="${DEGRADED_TARGETS}${DEGRADED_TARGETS:+ }${portfolio_id}"
        else
            FAILED_TARGETS="${FAILED_TARGETS}${FAILED_TARGETS:+ }${portfolio_id}"
            RC=$ONE_RC
        fi
    done
else
    "$DIR/mcr" fetch --scan --scan-only >> "$LOG" 2>&1
    RC=$?
    if [ "$RC" -eq "$EXIT_SCAN_DEGRADED" ]; then
        DEGRADED_TARGETS="one or more desks (see scan health)"
        RC=0
    fi
fi
set -e
if [ -n "$DEGRADED_TARGETS" ]; then
    log "SCAN DEGRADED (warning, not a job failure) -- degraded: $DEGRADED_TARGETS"
fi
log "=== SCAN COMPLETE (rc=$RC) ==="

# Telegram scan summary (non-fatal)
if [ "${#TARGETS[@]}" -gt 0 ]; then
    # Degraded desks are still reported to the human as not-OK.
    NOTIFY_FAILED="${FAILED_TARGETS}${FAILED_TARGETS:+${DEGRADED_TARGETS:+ }}${DEGRADED_TARGETS}"
    python3 scripts/telegram_notifier.py scan-summary \
        --ok "$OK_TARGETS" --failed "$NOTIFY_FAILED" >> "$LOG" 2>&1 || true
else
    PORTFOLIOS=$(python3 scripts/list_portfolios.py 2>>"$LOG" || true)
    if [ "$RC" -eq 0 ] && [ -z "$DEGRADED_TARGETS" ]; then
        python3 scripts/telegram_notifier.py scan-summary --ok "$(echo $PORTFOLIOS | tr '\n' ' ')" --failed "" >> "$LOG" 2>&1 || true
    else
        python3 scripts/telegram_notifier.py scan-summary --ok "" --failed "$(echo $PORTFOLIOS | tr '\n' ' ')" >> "$LOG" 2>&1 || true
    fi
fi
exit $RC
