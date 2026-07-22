#!/usr/bin/env bash
# DISABLED 2026-07-22 (audit 10.4).
#
# This script was the retired legacy daily pipeline. It called long-retired
# scripts (execute_sells.py, pick_from_watchlist.py, pattern_detector.py) and,
# in its UNIFIED_MODE branch, ran `unified_analysis.py --execute` in a bare loop
# with NONE of the P0/P1 guards, backups, locks, or the market-status gate. It
# is NOT in crontab and is referenced by nothing. Left as a hard refusal rather
# than deleted so an accidental invocation fails loudly instead of executing
# trades outside the entire safety stack.
#
# The live pipeline is: `mcr analyze` (manual) -> Telegram/dashboard approve ->
# execute_approved_actions (locked, atomic, market-gated). Cron: cron/scan.sh
# (watchlists) + cron/update.sh (book snapshots). See CLAUDE.md "Run it".

echo "run_daily.sh is DISABLED (audit 10.4) — it ran trades outside the safety stack." >&2
echo "Use 'mcr analyze' then approve, or cron/scan.sh + cron/update.sh. See CLAUDE.md." >&2
exit 1
