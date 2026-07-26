#!/usr/bin/env bash
# Claude Code Stop hook — MicroCapRebuilder verification gate (Boris-style).
#
# Fires when Claude finishes a turn. It classifies what the turn actually
# changed and runs only the matching checks:
#
#   changed *.py                  -> integration suite  ($PY -m pytest $PYTEST_ARGS)
#   changed dashboard/** (source) -> cd dashboard && npm run build
#   both                          -> both, additively; every failure is reported
#   neither                       -> nothing; the turn is allowed to end
#
# On failure it BLOCKS turn-end (exit 2) and feeds the failures back to Claude,
# but only for MAX_BLOCKS attempts per (session, repo) pair — after that it
# warns loudly and lets the turn end, so an unfixable failure can't trap the
# session. Missing tooling always fails OPEN: an environment problem is not a
# code regression and must never block.
#
# Switch scope: change PYTEST_ARGS below (e.g. to the full suite).
# Interrupt anytime with Esc if Claude gets stuck on an unfixable failure.
set -uo pipefail

PYTEST_ARGS="tests/integration/ -q"   # full suite: "tests/ scripts/tests/ -q"
MAX_BLOCKS=3                          # blocking attempts before giving up

# Repo root = two levels up from this script (.claude/hooks/verify.sh).
# Derived from BASH_SOURCE, not from $PWD or an absolute path, so the tracked
# hook works unchanged in main and in any future worktree checkout.
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)" || exit 0
cd "$ROOT" || exit 0   # can't locate repo → never block

# Read hook input (JSON on stdin); used for the session-scoped retry counter.
INPUT="$(cat)"

# ---------------------------------------------------------------------------
# Retry counter: scoped to (session_id, absolute repo path)
# ---------------------------------------------------------------------------
# Two Claudes in two worktrees, or two sessions in one repo, must never share
# an attempt budget — the key carries both halves.
STATE_DIR="${TMPDIR:-/tmp}"
STATE_DIR="${STATE_DIR%/}"

SESSION_RAW="$(printf '%s' "$INPUT" \
  | sed -n 's/.*"session_id"[[:space:]]*:[[:space:]]*"\([^"]*\)".*/\1/p' | head -1)"
SESSION_KEY="$(printf '%s' "$SESSION_RAW" | tr -c 'A-Za-z0-9_-' '_' | cut -c1-64)"
[ -n "$SESSION_KEY" ] || SESSION_KEY="nosession"

hash12() {  # 12 hex chars of the absolute target path; several fallbacks
  if command -v shasum >/dev/null 2>&1; then
    printf '%s' "$1" | shasum | cut -c1-12
  elif command -v md5 >/dev/null 2>&1; then
    printf '%s' "$1" | md5 | cut -c1-12
  elif command -v md5sum >/dev/null 2>&1; then
    printf '%s' "$1" | md5sum | cut -c1-12
  elif command -v cksum >/dev/null 2>&1; then
    printf '%s' "$1" | cksum | tr -cd '0-9' | cut -c1-12
  else
    printf 'nohashavail'
  fi
}
TARGET_KEY="$(hash12 "$ROOT")"
COUNTER="$STATE_DIR/mcr-verify.$SESSION_KEY.$TARGET_KEY.count"

# Sweep counters left by sessions that ended more than a day ago.
# -mmin +1440, not -mtime +1: whole-day rounding would keep a 25-hour-old file.
find "$STATE_DIR" -maxdepth 1 -type f -name 'mcr-verify.*.count' -mmin +1440 \
  -delete 2>/dev/null || true

read_attempts() {
  local n
  n="$(cat "$COUNTER" 2>/dev/null || printf '0')"
  case "$n" in ''|*[!0-9]*) n=0 ;; esac
  printf '%s' "$n"
}

# ---------------------------------------------------------------------------
# Changed-file collection (tracked edits + new untracked files) and routing
# ---------------------------------------------------------------------------
# node_modules/ and dashboard/dist/ are build output, not authored changes —
# filtered out BEFORE classification so they can never trigger a check.
CHANGED="$(
  {
    git diff --name-only HEAD 2>/dev/null
    git ls-files --others --exclude-standard 2>/dev/null
  } | grep -v -E '(^|/)node_modules/' \
    | grep -v -E '^dashboard/dist/' \
    | sed '/^$/d' | sort -u
)"

PY_CHANGED=0
DASH_CHANGED=0
while IFS= read -r f; do
  [ -n "$f" ] || continue
  case "$f" in
    *.py) PY_CHANGED=1 ;;
  esac
  case "$f" in
    dashboard/*)
      case "$f" in
        *.md) : ;;              # docs under dashboard/ aren't a build input
        *) DASH_CHANGED=1 ;;
      esac
      ;;
  esac
done <<EOF
$CHANGED
EOF

if [ "$PY_CHANGED" -eq 0 ] && [ "$DASH_CHANGED" -eq 0 ]; then
  # Nothing left to verify → the previous failure is no longer reachable from
  # this tree, so retire the attempt budget with it.
  rm -f "$COUNTER" 2>/dev/null || true
  exit 0   # chat / read-only / docs-only turn → allow stop
fi

# ---------------------------------------------------------------------------
# Behind-main notice — informational only, never gates and never skips a check
# ---------------------------------------------------------------------------
MAIN_REF=""
for r in main origin/main; do
  if git rev-parse --verify -q "$r" >/dev/null 2>&1; then MAIN_REF="$r"; break; fi
done
if [ -n "$MAIN_REF" ]; then
  BEHIND="$(git rev-list --count "HEAD..$MAIN_REF" 2>/dev/null || printf '0')"
  case "$BEHIND" in ''|*[!0-9]*) BEHIND=0 ;; esac
  if [ "$BEHIND" -gt 0 ]; then
    echo "verify.sh: NOTE — this branch is $BEHIND commit(s) behind $MAIN_REF." >&2
    echo "verify.sh: checks below still ran against the working tree as-is." >&2
  fi
fi

# ---------------------------------------------------------------------------
# Checks — each returns 0 (pass or skipped-fail-open) or 1 (real failure)
# ---------------------------------------------------------------------------
REPORT=""

run_python_check() {
  local PY OUT CODE
  if [ -x .venv/bin/python ]; then PY=".venv/bin/python"
  elif command -v python3 >/dev/null 2>&1; then PY="python3"
  else
    echo "verify.sh: no python interpreter found — skipping Python gate." >&2
    return 0
  fi

  OUT="$("$PY" -m pytest $PYTEST_ARGS 2>&1)"
  CODE=$?

  # Pytest itself missing = infra problem, not a code regression → don't block.
  if printf '%s' "$OUT" | grep -q 'No module named pytest'; then
    echo "verify.sh: pytest not available in $PY — skipping gate." >&2
    return 0
  fi

  [ "$CODE" -eq 0 ] && return 0

  REPORT="$REPORT
----- PYTHON: $PY -m pytest $PYTEST_ARGS -----
$(printf '%s\n' "$OUT" | tail -30)"
  return 1
}

run_dashboard_check() {
  local OUT CODE
  if [ ! -f dashboard/package.json ]; then
    echo "verify.sh: no dashboard/package.json — skipping dashboard build." >&2
    return 0
  fi
  if ! command -v npm >/dev/null 2>&1; then
    echo "verify.sh: npm not available — skipping dashboard build." >&2
    return 0
  fi
  if [ ! -d dashboard/node_modules ]; then
    echo "verify.sh: dashboard/node_modules missing — skipping dashboard build." >&2
    return 0
  fi

  OUT="$(cd dashboard && npm run build 2>&1)"
  CODE=$?
  [ "$CODE" -eq 0 ] && return 0

  REPORT="$REPORT
----- DASHBOARD: cd dashboard && npm run build -----
$(printf '%s\n' "$OUT" | tail -30)"
  return 1
}

FAILED=0
RAN=""
if [ "$PY_CHANGED" -eq 1 ]; then
  RAN="$RAN python"
  run_python_check || FAILED=1
fi
if [ "$DASH_CHANGED" -eq 1 ]; then
  RAN="$RAN dashboard"
  run_dashboard_check || FAILED=1
fi

# ---------------------------------------------------------------------------
# Verdict
# ---------------------------------------------------------------------------
if [ "$FAILED" -eq 0 ]; then
  rm -f "$COUNTER" 2>/dev/null || true   # green → clear this session's budget
  exit 0
fi

ATTEMPTS=$(( $(read_attempts) + 1 ))

# If the counter can't be persisted, every future turn would re-read 0 and block
# again as "attempt 1" — an unbounded loop. Report, warn loudly, allow stopping.
if ! { printf '%s' "$ATTEMPTS" > "$COUNTER"; } 2>/dev/null; then
  {
    echo "!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!"
    echo "!! verify.sh: verification is RED and the retry counter could NOT be"
    echo "!! written ($COUNTER)."
    echo "!! Without it the attempt budget cannot be tracked, so this gate would"
    echo "!! block forever at attempt 1. Allowing the turn to end instead."
    echo "!! Checks run:$RAN"
    echo "!! Do not treat this work as verified. Fix it or revert it."
    echo "!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!"
    printf '%s\n' "$REPORT"
  } >&2
  exit 0
fi

if [ "$ATTEMPTS" -le "$MAX_BLOCKS" ]; then
  {
    echo "Stop blocked (attempt $ATTEMPTS/$MAX_BLOCKS): verification is RED. Fix it before finishing."
    echo "Checks run:$RAN"
    printf '%s\n' "$REPORT"
  } >&2
  exit 2
fi

{
  echo "!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!"
  echo "!! verify.sh: STILL RED after $MAX_BLOCKS blocked attempts — GIVING UP."
  echo "!! Checks run:$RAN"
  echo "!! The turn is being allowed to end with FAILING verification."
  echo "!! Do not treat this work as verified. Fix it or revert it."
  echo "!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!"
  printf '%s\n' "$REPORT"
} >&2
exit 0
