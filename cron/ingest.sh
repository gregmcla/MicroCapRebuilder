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

DIR="$(cd "$(dirname "$0")/.." && pwd)"
LOG_DIR="$DIR/cron/logs"
LOG="$LOG_DIR/ingest_$(date +%Y%m%d)_$$.log"
mkdir -p "$LOG_DIR"

log() { echo "[$(date '+%H:%M:%S')] $*" | tee -a "$LOG"; }

# Belt-and-suspenders: skip weekends (mirrors scan.sh — the crontab line
# above already restricts to 1-5, this guards a manual/misconfigured run).
DOW=$(date +%u)
if [ "$DOW" -ge 6 ]; then
    log "Weekend detected -- skipping"
    exit 0
fi

# Shared market-data guard: ingestion and fleet scans both hit Yahoo and mutate
# the same bar caches.  They are not safe to overlap; the catch-up supervisor
# retries whichever job is deferred after the owner finishes.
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

# Keep the Mac awake for the duration of this script (no-op if already on AC
# power).
caffeinate -i &
CAFF_PID=$!
trap "kill $CAFF_PID 2>/dev/null || true; mcr_release_lockdir '$LOCKDIR' '$$'" EXIT INT TERM

log "=========================================="
log "NIGHTLY BAR-STORE INGEST START"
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
python3 scripts/ingest_daily.py >> "$LOG" 2>&1
RC=$?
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
