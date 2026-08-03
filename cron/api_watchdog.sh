#!/usr/bin/env bash
# API health check + Telegram bot watchdog
# Scheduled: every 15 minutes via crontab

DIR="$(cd "$(dirname "$0")/.." && pwd)"
LOG="$DIR/cron/logs/api_watchdog.log"
mkdir -p "$(dirname "$LOG")"

# Rotate log when it exceeds 500 KB (keeps one backup).
if [ -f "$LOG" ] && [ "$(wc -c < "$LOG")" -gt 512000 ]; then
    mv "$LOG" "${LOG}.1"
fi

# 2026-07-23 scan audit: this watchdog killed a healthy-but-BUSY API mid-scan.
# The /api/health route is sync, so under a heavy scan (467 threads, GIL) it
# missed a 5s deadline; the watchdog read that as "down" and pkill'd uvicorn,
# assassinating the scan. Fix: (1) a 15s deadline so a loaded-but-alive API can
# answer; (2) distinguish DEAD (process gone -> restart now) from SLOW (process
# alive but not answering -> a scan is likely running: tolerate it for up to
# STRIKE_LIMIT consecutive checks before force-restarting a genuinely wedged one).
STRIKE_FILE="/tmp/mcr_api_unhealthy_count"
STRIKE_LIMIT=3   # ~45 min at the 15-min cron cadence

HEALTH=$(curl -s --max-time 15 http://localhost:8001/api/health 2>/dev/null || echo "")

if [[ "$HEALTH" == *'"status":"ok"'* ]]; then
    rm -f "$STRIKE_FILE"   # healthy -> clear the strike counter
else
    RESTART=0
    if ! pgrep -f "uvicorn api.main:app" > /dev/null 2>&1; then
        echo "[$(date '+%Y-%m-%d %H:%M:%S')] API process GONE -- restarting now." >> "$LOG"
        rm -f "$STRIKE_FILE"
        RESTART=1
    else
        STRIKES=$(cat "$STRIKE_FILE" 2>/dev/null || echo 0)
        STRIKES=$((STRIKES + 1))
        echo "$STRIKES" > "$STRIKE_FILE"
        if [ "$STRIKES" -ge "$STRIKE_LIMIT" ]; then
            echo "[$(date '+%Y-%m-%d %H:%M:%S')] API alive but unhealthy ${STRIKES}/${STRIKE_LIMIT} -- restarting." >> "$LOG"
            rm -f "$STRIKE_FILE"
            RESTART=1
        else
            echo "[$(date '+%Y-%m-%d %H:%M:%S')] API alive but slow (scan likely running) -- NOT killing (strike ${STRIKES}/${STRIKE_LIMIT})." >> "$LOG"
        fi
    fi

    if [ "$RESTART" -eq 1 ]; then

    cd "$DIR"
    source .venv/bin/activate

    if [ -f .env ]; then
        set -a; source .env; set +a
    fi

    pkill -f "uvicorn api.main:app" 2>/dev/null || true
    sleep 1

    # Redirect API stdout/stderr to a separate file so it never bloats api_watchdog.log.
    API_STDOUT="/tmp/mcr_api.log"
    env -u DISABLE_SOCIAL nohup uvicorn api.main:app --host 127.0.0.1 --port 8001 \
        >> "$API_STDOUT" 2>&1 &

    sleep 8
    HEALTH=$(curl -s --max-time 15 http://localhost:8001/api/health 2>/dev/null || echo "")
    if [[ "$HEALTH" == *'"status":"ok"'* ]]; then
        echo "[$(date '+%Y-%m-%d %H:%M:%S')] API restarted OK (stdout -> $API_STDOUT)" >> "$LOG"
    else
        echo "[$(date '+%Y-%m-%d %H:%M:%S')] API restart FAILED" >> "$LOG"
    fi

    fi   # end: if RESTART
fi   # end: health check else-branch

# ── Telegram bot watchdog ─────────────────────────────────────────────────────
BOT_LOG="$DIR/cron/logs/telegram_bot.log"

if ! pgrep -f "telegram_bot.py" > /dev/null 2>&1; then
    echo "[$(date '+%Y-%m-%d %H:%M:%S')] Telegram bot down -- restarting..." >> "$LOG"

    cd "$DIR"
    source .venv/bin/activate
    if [ -f .env ]; then
        set -a; source .env; set +a
    fi

    nohup python3 scripts/telegram_bot.py >> "$BOT_LOG" 2>&1 &
    sleep 5

    if pgrep -f "telegram_bot.py" > /dev/null 2>&1; then
        echo "[$(date '+%Y-%m-%d %H:%M:%S')] Telegram bot restarted OK" >> "$LOG"
    else
        echo "[$(date '+%Y-%m-%d %H:%M:%S')] Telegram bot restart FAILED" >> "$LOG"
    fi
fi

# Cron does not replay jobs missed while the laptop slept. Launch the
# idempotent catch-up supervisor on every watchdog tick; its own advisory lock
# suppresses overlap, and it never analyzes or trades.
if [ "${MCR_DISABLE_CATCHUP:-0}" != "1" ]; then
    nohup bash "$DIR/cron/catchup.sh" > /dev/null 2>&1 < /dev/null &
fi
