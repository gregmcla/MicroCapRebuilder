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
GRADE_TIMEOUT_FLAG="/tmp/mcr_ingest_grade_timeout.$$"
cleanup() {
    if [ -n "$WATCHDOG_PID" ]; then kill "$WATCHDOG_PID" 2>/dev/null || true; fi
    if [ -n "$CAFF_PID" ]; then kill "$CAFF_PID" 2>/dev/null || true; fi
    rm -f "$TIMEOUT_FLAG" "$GRADE_TIMEOUT_FLAG"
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

# Deadlines. The ingest phase keeps its own cap. The whole job, including the
# separate evaluation grading step, stays inside MCR_INGEST_JOB_BUDGET_SECONDS so
# it ends before the hosted units' TimeoutStartSec=2h. On 2026-10-22 grading ran
# inside the ingest process, outlasted the single 5400 s watchdog, and the kill
# landed before the ingest record was written.
INGEST_TIMEOUT_SECONDS="${MCR_INGEST_TIMEOUT_SECONDS:-5400}"
case "$INGEST_TIMEOUT_SECONDS" in
    ''|*[!0-9]*|0) INGEST_TIMEOUT_SECONDS=5400 ;;
esac
JOB_BUDGET_SECONDS="${MCR_INGEST_JOB_BUDGET_SECONDS:-6600}"
case "$JOB_BUDGET_SECONDS" in
    ''|*[!0-9]*|0) JOB_BUDGET_SECONDS=6600 ;;
esac
GRADING_TERM_GRACE_SECONDS="${MCR_GRADING_TERM_GRACE_SECONDS:-60}"
case "$GRADING_TERM_GRACE_SECONDS" in
    ''|*[!0-9]*) GRADING_TERM_GRACE_SECONDS=60 ;;
esac
if [ "$INGEST_TIMEOUT_SECONDS" -gt "$JOB_BUDGET_SECONDS" ]; then
    INGEST_TIMEOUT_SECONDS="$JOB_BUDGET_SECONDS"
fi
JOB_START=$(date +%s)

# Run a command in the background with a deadline. On expiry: touch the flag,
# send TERM, allow the grace period, then KILL. The timer's own sleep is killed
# when the command finishes first, so no orphaned sleep outlives this script.
JOB_RC=0
run_with_deadline() {
    local seconds="$1" grace="$2" flag="$3" label="$4"
    shift 4
    "$@" >> "$LOG" 2>&1 &
    local job_pid=$!
    (
        timer_pid=""
        trap 'if [ -n "$timer_pid" ]; then kill "$timer_pid" 2>/dev/null; fi; exit 0' TERM
        sleep "$seconds" &
        timer_pid=$!
        wait "$timer_pid"
        if kill -0 "$job_pid" 2>/dev/null; then
            touch "$flag"
            log "$label TIMEOUT after ${seconds}s -- terminating pid $job_pid"
            kill -TERM "$job_pid" 2>/dev/null || true
            sleep "$grace" &
            timer_pid=$!
            wait "$timer_pid"
            kill -KILL "$job_pid" 2>/dev/null || true
        fi
    ) &
    WATCHDOG_PID=$!
    wait "$job_pid"
    JOB_RC=$?
    kill "$WATCHDOG_PID" 2>/dev/null || true
    wait "$WATCHDOG_PID" 2>/dev/null || true
    WATCHDOG_PID=""
}

INGEST_LOG="$DIR/data/market_store/meta/ingest_log.jsonl"
record_count() {
    if [ -f "$INGEST_LOG" ]; then wc -l < "$INGEST_LOG" | tr -d ' '; else echo 0; fi
}
RECORDS_BEFORE=$(record_count)

# The full ingest appends its record and leaves grading to the step below.
# What-if grading runs by default again. It was switched off on 2026-11-05 (v44):
# every outcome it wrote was MISSING_BENCHMARK_BARS because no index bars were
# stored, and it took about 77 minutes and 3.5 GB, which got it killed for memory.
# Both causes are fixed: the nightly ingest now always stores each desk's benchmark
# and SPY, and grading reads each ledger once and appends in batches. It is
# idempotent, so a skipped night is picked up by the next one.
# MCR_INGEST_RUN_GRADING=0 turns it off. Catch-up also sets MCR_INGEST_SKIP_GRADING=1,
# which wins over everything. Either way the ingest record is already durable.
INGEST_ARGS=("$@")
FULL_INGEST=0
if [ "${1:-}" != "--fundamentals-only" ]; then
    INGEST_ARGS=(--skip-grading)
    FULL_INGEST=1
fi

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
run_with_deadline "$INGEST_TIMEOUT_SECONDS" 10 "$TIMEOUT_FLAG" "INGEST" \
    python3 scripts/ingest_daily.py "${INGEST_ARGS[@]}"
RC=$JOB_RC
if [ -f "$TIMEOUT_FLAG" ]; then
    RC=124
fi
set -e
log "=== INGEST COMPLETE (rc=$RC) ==="

# Report only this run's own record. A killed or crashed run writes none, and
# the previous line in the sidecar is not this run's verdict.
if [ "$(record_count)" -gt "$RECORDS_BEFORE" ]; then
    log "VERDICT: $(tail -1 "$INGEST_LOG")"
else
    log "VERDICT: no ingest record written by this run"
fi

# Evaluation grading: telemetry over the store just written. It runs only after
# the record is durable, under the remaining job budget, and never changes RC.
if [ "$FULL_INGEST" -eq 1 ]; then
    if [ "$RC" -ne 0 ]; then
        log "EVALUATION GRADING SKIPPED: the ingest did not complete"
    elif [ "${MCR_INGEST_SKIP_GRADING:-0}" = "1" ]; then
        log "EVALUATION GRADING SKIPPED (MCR_INGEST_SKIP_GRADING=1)"
    elif [ "${MCR_INGEST_RUN_GRADING:-1}" = "0" ]; then
        log "EVALUATION GRADING OFF (MCR_INGEST_RUN_GRADING=0)"
    else
        REMAINING=$(( JOB_BUDGET_SECONDS - ($(date +%s) - JOB_START) ))
        if [ "$REMAINING" -le 0 ]; then
            log "EVALUATION GRADING SKIPPED: job budget of ${JOB_BUDGET_SECONDS}s exhausted"
        else
            log "=== EVALUATION GRADING START (deadline ${REMAINING}s) ==="
            set +e
            run_with_deadline "$REMAINING" "$GRADING_TERM_GRACE_SECONDS" \
                "$GRADE_TIMEOUT_FLAG" "EVALUATION GRADING" \
                python3 scripts/ingest_daily.py --grade-only
            GRADE_RC=$JOB_RC
            set -e
            if [ -f "$GRADE_TIMEOUT_FLAG" ] || [ "$GRADE_RC" -ne 0 ]; then
                log "EVALUATION GRADING INCOMPLETE (rc=$GRADE_RC): telemetry only; ingest rc stays $RC"
            else
                log "EVALUATION GRADING COMPLETE"
            fi
        fi
    fi
fi


# ── Factor efficacy refresh (own block; telemetry, never changes RC) ──────────
# Recomputes every active desk's factor_efficacy.json from the bars just ingested,
# so the Learning view, the PM's optional FACTOR EFFICACY block and MAX's candidate
# gates read this week's measurement, not a stale one. scripts/factor_efficacy.py
# --refresh-all isolates each desk (own failure, own time bound), keeps a desk's
# prior report when a run measures nothing, and exits 0 regardless.
# Own hard deadline: MCR_EFFICACY_TIMEOUT_SECONDS (default 1500 s), never past the
# job budget. MCR_INGEST_SKIP_EFFICACY=1 turns it off.
if [ "$FULL_INGEST" -eq 1 ]; then
    if [ "$RC" -ne 0 ]; then
        log "FACTOR EFFICACY REFRESH SKIPPED: the ingest did not complete"
    elif [ "${MCR_INGEST_SKIP_EFFICACY:-0}" = "1" ]; then
        log "FACTOR EFFICACY REFRESH SKIPPED (MCR_INGEST_SKIP_EFFICACY=1)"
    else
        EFFICACY_SECONDS="${MCR_EFFICACY_TIMEOUT_SECONDS:-1500}"
        case "$EFFICACY_SECONDS" in
            ''|*[!0-9]*|0) EFFICACY_SECONDS=1500 ;;
        esac
        EFFICACY_REMAINING=$(( JOB_BUDGET_SECONDS - ($(date +%s) - JOB_START) ))
        if [ "$EFFICACY_SECONDS" -gt "$EFFICACY_REMAINING" ]; then
            EFFICACY_SECONDS="$EFFICACY_REMAINING"
        fi
        EFFICACY_MIN_SECONDS="${MCR_EFFICACY_MIN_SECONDS:-60}"
        case "$EFFICACY_MIN_SECONDS" in
            ''|*[!0-9]*) EFFICACY_MIN_SECONDS=60 ;;
        esac
        if [ "$EFFICACY_SECONDS" -lt "$EFFICACY_MIN_SECONDS" ]; then
            log "FACTOR EFFICACY REFRESH SKIPPED: under ${EFFICACY_MIN_SECONDS}s of job budget left"
        else
            EFFICACY_TIMEOUT_FLAG="/tmp/mcr_ingest_efficacy_timeout.$$"
            log "=== FACTOR EFFICACY REFRESH START (deadline ${EFFICACY_SECONDS}s) ==="
            set +e
            # No new desk is started in the last fifth of the budget; the hard
            # deadline then only has to catch a hung fetch.
            run_with_deadline "$EFFICACY_SECONDS" "$GRADING_TERM_GRACE_SECONDS" "$EFFICACY_TIMEOUT_FLAG" \
                "FACTOR EFFICACY REFRESH" \
                python3 scripts/factor_efficacy.py --refresh-all \
                --deadline $(( EFFICACY_SECONDS * 4 / 5 ))
            EFFICACY_RC=$JOB_RC
            set -e
            if [ -f "$EFFICACY_TIMEOUT_FLAG" ] || [ "$EFFICACY_RC" -ne 0 ]; then
                log "FACTOR EFFICACY REFRESH INCOMPLETE (rc=$EFFICACY_RC): telemetry only; ingest rc stays $RC"
            else
                log "=== FACTOR EFFICACY REFRESH COMPLETE ==="
            fi
            rm -f "$EFFICACY_TIMEOUT_FLAG"
        fi
    fi
fi

exit $RC
