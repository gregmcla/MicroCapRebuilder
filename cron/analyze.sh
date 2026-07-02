#!/usr/bin/env bash
# Market-open analyze — AI allocation dry run, sends Telegram proposals for approval
# Scheduled: 9:35 AM ET, Monday–Friday via crontab
# Execution is triggered by user tapping APPROVE in Telegram, not this script.
#
# NOTE: Mac sleeps at 11:30 PM daily and may not be awake at 9:35 AM. To reliably
# fire this job, add a scheduled wake (one-time admin command):
#   sudo pmset repeat wakeorpoweron MTWRF 06:25:00
# (The 6:25 AM wake also covers this 9:35 AM job if the Mac stays awake between them.)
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

# Overlap guard: skip if a prior analyze run is still in progress.
LOCKDIR="/tmp/mcr_analyze.lock"
if ! mkdir "$LOCKDIR" 2>/dev/null; then
    log "Another analyze is already running ($LOCKDIR exists) -- skipping this run"
    exit 0
fi
trap "rmdir '$LOCKDIR' 2>/dev/null || true" EXIT INT TERM

# Keep Mac awake for the duration of this script.
caffeinate -i &
CAFF_PID=$!
trap "kill $CAFF_PID 2>/dev/null || true; rmdir '$LOCKDIR' 2>/dev/null || true" EXIT INT TERM

log "=========================================="
log "MARKET-OPEN ANALYZE START"
log "=========================================="

cd "$DIR"
source .venv/bin/activate
export DISABLE_SOCIAL=true

if [ -f .env ]; then
    set -a; source .env; set +a
fi

PORTFOLIOS=$(python3 scripts/list_portfolios.py 2>>"$LOG")
if [ -z "$PORTFOLIOS" ]; then
    log "ERROR: list_portfolios.py returned no portfolios -- aborting"
    exit 1
fi

COUNT=0
FAILED=0

for PORTFOLIO in $PORTFOLIOS; do
    log "Analyzing: $PORTFOLIO"

    # Self-heal: if this portfolio's watchlist is stale (>2h) — e.g. the 6:30 AM
    # scan was missed (Mac asleep) or failed — scan it now so we don't allocate
    # against stale candidates. 180s timeout matches scan.sh (warm ~12s, cold ~80s).
    WATCHLIST="$DIR/data/portfolios/$PORTFOLIO/watchlist.jsonl"
    STALE_SECS=7200  # 2 hours
    NEEDS_SCAN=0
    if [ ! -f "$WATCHLIST" ]; then
        log "  watchlist missing -- scanning before analyze"
        NEEDS_SCAN=1
    else
        AGE=$(( $(date +%s) - $(stat -f %m "$WATCHLIST" 2>/dev/null || echo 0) ))
        if [ "$AGE" -ge "$STALE_SECS" ]; then
            log "  watchlist stale (${AGE}s > 2h) -- scanning before analyze"
            NEEDS_SCAN=1
        fi
    fi
    if [ "$NEEDS_SCAN" -eq 1 ]; then
        if timeout 180 python3 scripts/watchlist_manager.py --update --portfolio "$PORTFOLIO" >> "$LOG" 2>&1; then
            log "  pre-analyze scan ok: $PORTFOLIO"
        else
            SCAN_EXIT=$?
            log "  pre-analyze scan failed (exit $SCAN_EXIT) -- analyzing on existing watchlist"
        fi
    fi

    # Call the analyze API endpoint — writes .last_analysis.json, returns HTTP 200 on success.
    # --max-time 300 is the per-portfolio timeout.
    HTTP_STATUS=$(curl -s -o /dev/null -w "%{http_code}" \
        -X POST "http://localhost:8001/api/$PORTFOLIO/analyze" \
        --max-time 300 2>>"$LOG")

    if [ "$HTTP_STATUS" -eq 200 ] 2>/dev/null; then
        log "  analysis ok: $PORTFOLIO (HTTP $HTTP_STATUS)"
        COUNT=$((COUNT + 1))
        # Send Telegram proposal message (non-fatal — if no proposals, sends nothing)
        python3 scripts/telegram_notifier.py proposals \
            --portfolio "$PORTFOLIO" >> "$LOG" 2>&1 || true
    else
        log "  FAILED: $PORTFOLIO (HTTP $HTTP_STATUS)"
        FAILED=$((FAILED + 1))
    fi
done

log "=========================================="
log "ANALYZE COMPLETE -- $COUNT ok, $FAILED failed"
log "=========================================="
