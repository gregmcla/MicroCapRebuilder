#!/usr/bin/env bash
# Nightly local bar-store ingest — refreshes the Parquet bar store for the
# fleet universe + held positions, amortized fundamentals slice, corp-action
# heal/quarantine (Phase 3.4/3.5, scripts/ingest_daily.py).
#
# Crontab line (DOCUMENTED here for the operator — NOT installed by this
# script or any automation; crontab changes are Greg's call, `crontab -e`):
#   0 17 * * 1-5 /Users/gregmclaughlin/MicroCapRebuilder/cron/ingest.sh
# 17:00 ET, weekdays: after the 16:00 close so the day's bars have settled,
# and well before cron/scan.sh's 06:30 AM pre-market scan so the store is
# warm for it.
set -euo pipefail

if [ "$#" -gt 1 ] || { [ "$#" -eq 1 ] && [ "$1" != "--fundamentals-only" ]; }; then
    echo "usage: $0 [--fundamentals-only]" >&2
    exit 64
fi
MODE_LABEL="NIGHTLY BAR-STORE INGEST"
if [ "${1:-}" = "--fundamentals-only" ]; then
    MODE_LABEL="FUNDAMENTALS DEBT CATCH-UP"
fi

DIR="$(cd "$(dirname "$0")/.." && pwd)"
LOG_DIR="$DIR/cron/logs"
LOG="$LOG_DIR/ingest_$(date +%Y%m%d)_$$.log"
mkdir -p "$LOG_DIR"

log() { echo "[$(date '+%H:%M:%S')] $*" | tee -a "$LOG"; }

# Normal/manual weekend runs still skip. The catch-up supervisor may opt in to
# replay a missed weekday ingest; it never schedules weekend scans or books.
DOW=$(date +%u)
if [ "$DOW" -ge 6 ] && [ "${MCR_ALLOW_WEEKEND_INGEST:-0}" != "1" ]; then
    log "Weekend detected -- skipping"
    exit 0
fi

# Shared market-data guard: ingestion and fleet scans both hit Yahoo and mutate
# the same bar caches.  They are not safe to overlap; the catch-up supervisor
# retries whichever job is deferred after the owner finishes.
LOCKDIR="${MCR_MARKET_DATA_LOCKDIR:-/tmp/mcr_market_data.lock}"
source "$DIR/cron/lockdir.sh"
if mcr_acquire_lockdir "$LOCKDIR" "market-data job" 5400; then
    log "$MCR_LOCK_MESSAGE"
else
    LOCK_RC=$?
    log "$MCR_LOCK_MESSAGE"
    exit "$LOCK_RC"
fi
CAFF_PID=""
WATCHDOG_PID=""
TIMEOUT_FLAG="/tmp/mcr_ingest_timeout.$$"
cleanup() {
    if [ -n "$WATCHDOG_PID" ]; then kill "$WATCHDOG_PID" 2>/dev/null || true; fi
    if [ -n "$CAFF_PID" ]; then kill "$CAFF_PID" 2>/dev/null || true; fi
    rm -f "$TIMEOUT_FLAG"
    mcr_release_lockdir "$LOCKDIR" "$$"
}
trap cleanup EXIT
trap 'exit 130' INT
trap 'exit 143' TERM

# Keep the Mac awake for the duration of this script (no-op if already on AC
# power).
CAFF_PID=""
if command -v caffeinate >/dev/null 2>&1; then
    caffeinate -i &
    CAFF_PID=$!
fi

log "=========================================="
log "$MODE_LABEL START"
log "=========================================="

cd "$DIR"
source .venv/bin/activate
# Same footgun as scan.sh: cron inherits maxfiles=256; the fleet-universe
# fetch needs far more open fds than that.
ulimit -n 8192 2>/dev/null || true
if [ -f .env ]; then
    set -a; source .env; set +a
fi
unset DISABLE_SOCIAL

log "=== INGEST START ==="
# Run the ingest with -e relaxed just for this call so we can capture its
# real exit code below instead of letting `set -e` kill the script before
# we get to decide what the code means. ingest_daily.py's ingest() isolates
# every per-ticker failure internally and always returns normally on a
# degraded-but-completed run (high quarantined/low covered) -- so a non-zero
# RC here can ONLY mean the script itself failed to run (missing module,
# corrupt store, uncaught bug), which we DO want to surface as a cron
# failure. A partial/degraded ingest is reported in the JSON verdict below,
# never treated as a failure.
set +e
INGEST_TIMEOUT_SECONDS="${MCR_INGEST_TIMEOUT_SECONDS:-5400}"
case "$INGEST_TIMEOUT_SECONDS" in
    ''|*[!0-9]*|0) INGEST_TIMEOUT_SECONDS=5400 ;;
esac
python3 scripts/ingest_daily.py "$@" >> "$LOG" 2>&1 &
INGEST_PID=$!
(
    sleep "$INGEST_TIMEOUT_SECONDS"
    if kill -0 "$INGEST_PID" 2>/dev/null; then
        touch "$TIMEOUT_FLAG"
        log "INGEST TIMEOUT after ${INGEST_TIMEOUT_SECONDS}s -- terminating pid $INGEST_PID"
        kill -TERM "$INGEST_PID" 2>/dev/null || true
        sleep 10
        kill -KILL "$INGEST_PID" 2>/dev/null || true
    fi
) &
WATCHDOG_PID=$!
wait "$INGEST_PID"
RC=$?
kill "$WATCHDOG_PID" 2>/dev/null || true
wait "$WATCHDOG_PID" 2>/dev/null || true
WATCHDOG_PID=""
if [ -f "$TIMEOUT_FLAG" ]; then
    RC=124
fi
set -e
log "=== INGEST COMPLETE (rc=$RC) ==="

# Tail the one-line JSON verdict into this log so a human can see what
# happened without opening the sidecar file separately.
INGEST_LOG="$DIR/data/market_store/meta/ingest_log.jsonl"
if [ -f "$INGEST_LOG" ]; then
    log "VERDICT: $(tail -1 "$INGEST_LOG")"
else
    log "VERDICT: no ingest_log.jsonl found at $INGEST_LOG"
fi

exit $RC
