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
ulimit -n 8192 2>/dev/null || true  # audit 0.3
if [ -f .env ]; then set -a; source .env; set +a; fi
export DISABLE_SOCIAL=true

# factor_learning CLI removed 2026-07-10: its __main__ only PRINTS weight
# suggestions (never applies them) — a read-only demo burning a full
# per-portfolio loop every cron run. Weight learning happens in
# bayesian_weights, triggered by execute-with-sells.

# Shadow bench (Phase 0.1, 2026-07-10): grade every desk's menus, PM picks,
# and refusals vs SPY at 5/10/20d horizons from cached bars. Non-fatal.
python3 scripts/shadow_bench.py >> "$LOG" 2>&1 || true

log "=== UPDATE COMPLETE ==="
# Audit 10.2 / E3: PORTFOLIOS was referenced here but NEVER assigned in this
# file (only in scan.sh/execute.sh), so under `set -u` the reference errored,
# `|| true` swallowed it, and the thrice-daily heartbeat went out with ZERO
# portfolios every day. Assign it the same way scan.sh does.
PORTFOLIOS=$(python3 scripts/list_portfolios.py 2>>"$LOG" || true)
if [ -z "${PORTFOLIOS:-}" ]; then
    log "WARN: no active portfolios resolved for the snapshot heartbeat"
fi
python3 scripts/telegram_notifier.py update-snapshot \
    --ok "$(echo "${PORTFOLIOS:-}" | tr '\n' ' ')" --failed "" >> "$LOG" 2>&1 || true
