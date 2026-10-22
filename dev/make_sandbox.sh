#!/usr/bin/env bash
# Create (or refresh) the local dev sandbox: a separate checkout of main with
# its own copy of data/, so you can click around and try changes without
# touching the real repo, the VPS, Telegram, or (by default) paid AI.
#
#   dev/make_sandbox.sh            create .worktrees/sandbox, or refresh its code to main
#   dev/make_sandbox.sh --reseed   also replace the sandbox data with a fresh copy
#
# Then: cd .worktrees/sandbox && dev/run_sandbox.sh
#
# Every data path in the code resolves inside its own checkout, so the
# sandbox reads and writes .worktrees/sandbox/data only. The seed is this
# Mac's data/ copy, which is older than the VPS; backups (11 GB) are skipped.
set -euo pipefail

REPO="$(cd "$(dirname "$0")/.." && pwd)"
SANDBOX="$REPO/.worktrees/sandbox"
RESEED=0
[ "${1:-}" = "--reseed" ] && RESEED=1

if [ "$(git -C "$REPO" rev-parse --show-toplevel)" != "$REPO" ]; then
    echo "Run this from the main checkout, not from inside a sandbox." >&2; exit 2
fi
if [ -f "$REPO/.mcr-sandbox" ]; then
    echo "This checkout is itself a sandbox; run make_sandbox.sh from the main repo." >&2; exit 2
fi

if [ ! -d "$SANDBOX" ]; then
    echo "Creating sandbox checkout at $SANDBOX (detached at main)..."
    git -C "$REPO" worktree add --detach "$SANDBOX" main
    RESEED=1
else
    if [ -n "$(git -C "$SANDBOX" status --porcelain --untracked-files=no)" ]; then
        echo "Sandbox has uncommitted code edits; leaving its code as is."
    else
        echo "Refreshing sandbox code to main..."
        git -C "$SANDBOX" checkout --quiet --detach main
    fi
fi

if [ "$RESEED" = 1 ]; then
    echo "Seeding sandbox data from $REPO/data (skipping backups)..."
    mkdir -p "$SANDBOX/data"
    rsync -a --delete --exclude 'backups/' "$REPO/data/" "$SANDBOX/data/"
fi

# Reuse the main checkout's installed dependencies (read-only use).
ln -sfn "$REPO/.venv" "$SANDBOX/.venv"
ln -sfn "$REPO/dashboard/node_modules" "$SANDBOX/dashboard/node_modules"
printf 'MAIN_REPO=%s\n' "$REPO" > "$SANDBOX/.mcr-sandbox"

echo
echo "Sandbox ready. Start it with:"
echo "  cd $SANDBOX && dev/run_sandbox.sh"
