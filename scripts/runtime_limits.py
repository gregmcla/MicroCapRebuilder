#!/usr/bin/env python3
"""Raise the open-file soft limit so cron scans don't hit Errno 24.

Audit 0.3 / ops F2: cron inherits `launchctl limit maxfiles` = 256 (soft),
while an interactive shell has 1048576. A 3000-ticker scan with a thread-pool
sector fan-out plus hundreds of cache pickle reads/writes blows past 256 under
cron but never by hand — which is exactly why the cache-deletion spiral looked
intermittent and unreproducible.

Import this module (or call `raise_fd_limit()`) at scan/process entry. It is a
best-effort no-op where it can't help (e.g. hard limit already low); it never
raises.
"""

import resource

_TARGET_SOFT = 8192


def raise_fd_limit(target: int = _TARGET_SOFT) -> tuple[int, int]:
    """Raise RLIMIT_NOFILE soft limit toward `target` (bounded by the hard limit).

    Returns the (soft, hard) limit in effect after the attempt. Never raises.
    """
    try:
        soft, hard = resource.getrlimit(resource.RLIMIT_NOFILE)
        desired = min(target, hard) if hard != resource.RLIM_INFINITY else target
        if soft < desired:
            resource.setrlimit(resource.RLIMIT_NOFILE, (desired, hard))
            soft = desired
        return resource.getrlimit(resource.RLIMIT_NOFILE)
    except (ValueError, OSError) as e:
        # Can't raise it (permissions / hard cap) — log and carry on.
        try:
            print(f"  [runtime_limits] could not raise fd limit: {e}")
        except Exception:
            pass
        try:
            return resource.getrlimit(resource.RLIMIT_NOFILE)
        except Exception:
            return (0, 0)


# Raise on import so any process that imports this (scans, the API) benefits.
raise_fd_limit()
