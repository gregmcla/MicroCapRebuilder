#!/usr/bin/env bash
# Launch GScott — kills any old instances + starts API + Telegram bot + dashboard.
# Usage: ~/MicroCapRebuilder/restart.sh
#
# Exits as soon as the three services are up. It previously could hang forever
# AFTER a successful start, for two independent reasons, both fixed here:
#
#   1. The health `curl`s had no timeout. A request issued while Vite is still
#      doing its first dep-optimise can sit on an open connection indefinitely,
#      so the script blocked on a check even though everything was running.
#   2. The background services inherited the caller's stdin/stdout. Run through
#      a pipe (`./restart.sh | tee`), a child holding the pipe's write end keeps
#      the reader waiting even once this script has finished. Each service now
#      gets `< /dev/null` and is `disown`ed.
#
# Unchanged on purpose: DISABLE_SOCIAL=true, the log paths, and above all the
# LOCALHOST-ONLY binds. The API has no auth and Vite proxies /api straight to
# it, so `--host 127.0.0.1` here and `server.host` in dashboard/vite.config.ts
# are both load-bearing (audit 9.1). Do not relax either.
set -u
cd "$(dirname "$0")"

DIR="$(pwd)"
API_LOG="/tmp/mcr_api.log"
BOT_LOG="$DIR/cron/logs/telegram_bot.log"
DASH_LOG="/tmp/mcr_dashboard.log"

mkdir -p "$DIR/cron/logs"

# ── stop anything already running ──────────────────────────────────────────
# pgrep -f with explicit patterns rather than `ps | grep | awk`: the old form
# also matched any unrelated command line containing "vite", and relied on
# `xargs -r`, which is a GNU extension.
for pat in "uvicorn api.main:app" "scripts/telegram_bot.py" "node_modules/.bin/vite"; do
    pids=$(pgrep -f "$pat" || true)
    if [ -n "$pids" ]; then
        kill -9 $pids 2>/dev/null
    fi
done
sleep 2

# ── start the three services, fully detached ───────────────────────────────
source .venv/bin/activate

DISABLE_SOCIAL=true nohup uvicorn api.main:app --host 127.0.0.1 --port 8001 \
    > "$API_LOG" 2>&1 < /dev/null &
API_PID=$!
disown $API_PID

DISABLE_SOCIAL=true nohup python3 scripts/telegram_bot.py \
    > "$BOT_LOG" 2>&1 < /dev/null &
BOT_PID=$!
disown $BOT_PID

(
    cd dashboard
    DISABLE_SOCIAL=true nohup npm run dev > "$DASH_LOG" 2>&1 < /dev/null &
    echo $! > /tmp/mcr_vite.pid
    disown
)
VITE_PID=$(cat /tmp/mcr_vite.pid 2>/dev/null || echo "?")

# ── wait for readiness, bounded on both axes ───────────────────────────────
# --max-time caps a single stalled request; the loop caps the total wait. A
# service that never comes up makes this exit non-zero instead of blocking, so
# a caller can tell "failed" from "still starting".
wait_for() {
    url="$1"; name="$2"; tries=0
    while [ "$tries" -lt 30 ]; do
        if curl -s --max-time 3 -o /dev/null "$url"; then
            return 0
        fi
        tries=$((tries + 1))
        sleep 1
    done
    echo "  WARNING: $name did not answer at $url within 30s"
    return 1
}

RC=0
wait_for "http://localhost:8001/api/health" "API" || RC=1
wait_for "http://localhost:5173/" "Dashboard" || RC=1

# Reconcile maintenance missed while the laptop was asleep. This is detached:
# a stale fleet scan or ingest may take a while, but service startup should not.
# The catch-up path is idempotent and never analyzes or executes trades.
nohup bash "$DIR/cron/catchup.sh" > /dev/null 2>&1 < /dev/null &
disown

echo
echo "GScott is running:"
echo "  Dashboard: http://localhost:5173   (pid $VITE_PID)"
echo "  API:       http://localhost:8001   (pid $API_PID)"
echo "  Telegram:  bot polling             (pid $BOT_PID)"
echo
curl -s --max-time 5 -o /dev/null -w "  API health:       %{http_code} (should be 200)\n" \
    http://localhost:8001/api/health || echo "  API health:       unreachable"
curl -s --max-time 5 -o /dev/null -w "  Dashboard health: %{http_code} (should be 200)\n" \
    http://localhost:5173/ || echo "  Dashboard health: unreachable"

exit $RC
