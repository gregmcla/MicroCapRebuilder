#!/bin/bash
# Launch the GScott Trading Cockpit — FastAPI + React dev server + Telegram bot
# Usage: ./run_dashboard.sh

set -e

DIR="$(cd "$(dirname "$0")" && pwd)"
cd "$DIR"

# Colors
CYAN='\033[0;36m'
GREEN='\033[0;32m'
NC='\033[0m'

cleanup() {
    echo ""
    echo -e "${CYAN}Shutting down...${NC}"
    kill $API_PID $VITE_PID $BOT_PID 2>/dev/null
    wait $API_PID $VITE_PID $BOT_PID 2>/dev/null
    echo -e "${GREEN}Done.${NC}"
}
trap cleanup EXIT INT TERM

echo -e "${CYAN}Starting GScott Trading Cockpit${NC}"
echo ""

# Start FastAPI
echo -e "  API:       ${GREEN}http://localhost:8001${NC}"
source .venv/bin/activate
env -u DISABLE_SOCIAL uvicorn api.main:app --host 127.0.0.1 --port 8001 &  # audit 9.1: localhost only (API has no auth)
API_PID=$!

# Start Telegram bot
echo -e "  Telegram:  ${GREEN}bot running (logs → cron/logs/telegram_bot.log)${NC}"
mkdir -p cron/logs
env -u DISABLE_SOCIAL python3 scripts/telegram_bot.py >> cron/logs/telegram_bot.log 2>&1 &
BOT_PID=$!

# Start Vite dev server
echo -e "  Dashboard: ${GREEN}http://localhost:5173${NC}"
cd dashboard
npm run dev &  # audit 9.1: vite.config.ts sets server.host: "127.0.0.1" explicitly — the bind comes
# from the config, NOT from the absence of a --host flag. Vite proxies /api to the unauthenticated
# API, so binding all interfaces would hand the LAN every money route. Don't relax it.
VITE_PID=$!
cd "$DIR"

echo ""
echo -e "${CYAN}Keyboard shortcuts: A=analyze  E=execute  R=refresh  1/2/3=tabs${NC}"
echo -e "Press Ctrl+C to stop."
echo ""

# Wait for all processes (macOS bash lacks wait -n)
wait $API_PID $VITE_PID $BOT_PID
