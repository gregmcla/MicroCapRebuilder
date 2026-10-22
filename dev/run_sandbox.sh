#!/usr/bin/env bash
# Run the local dev sandbox: API on 127.0.0.1:8101, dashboard on 127.0.0.1:5273.
# Refuses to run outside a sandbox made by dev/make_sandbox.sh.
#
#   dev/run_sandbox.sh               no Telegram bot, all credentials cleared:
#                                    no paid AI calls, no Public.com quotes
#   dev/run_sandbox.sh --allow-paid  load the main repo's .env, so Analyze and
#                                    "Propose Matching Settings" make real, paid
#                                    AI calls (still no Telegram bot)
set -euo pipefail

DIR="$(cd "$(dirname "$0")/.." && pwd)"
cd "$DIR"
if [ ! -f .mcr-sandbox ]; then
    echo "Not a sandbox checkout (.mcr-sandbox missing). Run dev/make_sandbox.sh from the main repo." >&2
    exit 2
fi
MAIN_REPO="$(sed -n 's/^MAIN_REPO=//p' .mcr-sandbox)"
if [ "$DIR" = "$MAIN_REPO" ]; then
    echo "Refusing: this is the main checkout." >&2; exit 2
fi

API_PORT=8101
UI_PORT=5273
for port in $API_PORT $UI_PORT; do
    if lsof -nP -iTCP:$port -sTCP:LISTEN >/dev/null 2>&1; then
        echo "Port $port is already in use; is a sandbox already running?" >&2; exit 2
    fi
done

# Never inherit credentials or hosted/bot settings from the calling shell.
for var in ANTHROPIC_API_KEY OPENAI_API_KEY PUBLIC_API_KEY PUBLIC_SECRET_KEY \
           TELEGRAM_BOT_TOKEN TELEGRAM_CHAT_ID MCR_PRIVATE_HOSTED MCR_HOSTED_PROFILE \
           MCR_DATA_DIR MCR_ALLOW_REAL_CACHE; do
    unset "$var"
done
PAID="off"
if [ "${1:-}" = "--allow-paid" ]; then
    if [ -f "$MAIN_REPO/.env" ]; then
        set -a; source "$MAIN_REPO/.env"; set +a
        unset TELEGRAM_BOT_TOKEN TELEGRAM_CHAT_ID
        PAID="ON (real, billed AI calls)"
    else
        echo "No $MAIN_REPO/.env to load; staying with paid calls off." >&2
    fi
fi
export DISABLE_SOCIAL=true

cleanup() {
    kill ${API_PID:-} ${UI_PID:-} 2>/dev/null || true
    wait ${API_PID:-} ${UI_PID:-} 2>/dev/null || true
}
trap cleanup EXIT INT TERM

echo "DEV SANDBOX  ($DIR)"
echo "  data:      $DIR/data   (copy; the real repo and the VPS are untouched)"
echo "  paid AI:   $PAID"
echo "  telegram:  off"
echo "  API:       http://127.0.0.1:$API_PORT"
echo "  dashboard: http://127.0.0.1:$UI_PORT"
echo

.venv/bin/python -m uvicorn api.main:app --host 127.0.0.1 --port $API_PORT &
API_PID=$!
(cd dashboard && VITE_API_TARGET="http://127.0.0.1:$API_PORT" VITE_MCR_SANDBOX=1 \
    npm run dev -- --port $UI_PORT --strictPort) &
UI_PID=$!
wait
