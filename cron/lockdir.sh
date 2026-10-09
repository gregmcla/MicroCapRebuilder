#!/usr/bin/env bash
# Crash-recoverable mkdir lock for macOS cron wrappers (which have no flock(1)).
# Source this file; do not execute it directly.

MCR_LOCK_MESSAGE=""

mcr_acquire_lockdir() {
    local lock_dir="$1"
    local job_name="$2"
    local stale_after_seconds="${3:-3600}"
    local pid_file="$lock_dir/pid"
    local owner_pid lock_mtime now_epoch lock_age unexpected stale_dir

    if mkdir "$lock_dir" 2>/dev/null; then
        if ! printf '%s\n' "$$" > "$pid_file"; then
            rmdir "$lock_dir" 2>/dev/null || true
            MCR_LOCK_MESSAGE="could not record owner PID for $job_name lock"
            return 1
        fi
        MCR_LOCK_MESSAGE="Acquired $job_name lock (pid $$)"
        return 0
    fi

    owner_pid="$(cat "$pid_file" 2>/dev/null || true)"
    case "$owner_pid" in
        ''|*[!0-9]*) owner_pid="" ;;
        *)
            if kill -0 "$owner_pid" 2>/dev/null; then
                MCR_LOCK_MESSAGE="Another $job_name is running (pid $owner_pid) -- deferring this run"
                return 75
            fi
            ;;
    esac

    # A legacy/pre-PID lock may represent the tiny window between mkdir and
    # writing pid. Never steal a young one. Old ownerless locks are abandoned
    # crash fossils; the former wrappers left these forever after SIGKILL.
    if [ -z "$owner_pid" ]; then
        if [ "$(uname -s)" = "Darwin" ]; then
            lock_mtime="$(stat -f '%m' "$lock_dir" 2>/dev/null || echo 0)"
        else
            lock_mtime="$(stat -c '%Y' "$lock_dir" 2>/dev/null || echo 0)"
        fi
        now_epoch="$(date +%s)"
        lock_age=$((now_epoch - lock_mtime))
        if [ "$lock_mtime" -le 0 ] || [ "$lock_age" -lt "$stale_after_seconds" ]; then
            MCR_LOCK_MESSAGE="$job_name lock has no owner PID and is only ${lock_age}s old -- deferring this run"
            return 75
        fi
    fi

    unexpected="$(find "$lock_dir" -mindepth 1 -maxdepth 1 ! -name pid -print -quit 2>/dev/null || true)"
    if [ -n "$unexpected" ]; then
        MCR_LOCK_MESSAGE="$job_name lock contains unexpected data ($unexpected) -- refusing recovery"
        return 1
    fi

    stale_dir="${lock_dir}.stale.$$"
    if ! mv "$lock_dir" "$stale_dir" 2>/dev/null; then
        MCR_LOCK_MESSAGE="$job_name lock changed during recovery -- deferring this run"
        return 75
    fi
    rm -f "$stale_dir/pid"
    if ! rmdir "$stale_dir" 2>/dev/null; then
        MCR_LOCK_MESSAGE="could not remove recovered $job_name lock $stale_dir"
        return 1
    fi
    if ! mkdir "$lock_dir" 2>/dev/null; then
        MCR_LOCK_MESSAGE="another $job_name acquired the lock during recovery -- deferring this run"
        return 75
    fi
    if ! printf '%s\n' "$$" > "$pid_file"; then
        rmdir "$lock_dir" 2>/dev/null || true
        MCR_LOCK_MESSAGE="could not record owner PID for recovered $job_name lock"
        return 1
    fi
    MCR_LOCK_MESSAGE="Recovered abandoned $job_name lock and acquired it (pid $$)"
    return 0
}

mcr_release_lockdir() {
    local lock_dir="$1"
    local expected_pid="${2:-$$}"
    local pid_file="$lock_dir/pid"
    local owner_pid
    owner_pid="$(cat "$pid_file" 2>/dev/null || true)"
    if [ "$owner_pid" != "$expected_pid" ]; then
        return 0
    fi
    rm -f "$pid_file"
    rmdir "$lock_dir" 2>/dev/null || true
}
