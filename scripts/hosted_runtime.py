"""Opt-in private-hosted admission. Inactive for the existing Mac runtime."""
import fcntl
import os
import threading
from contextlib import contextmanager
from pathlib import Path

_activity_lock = threading.Lock()
_requests = 0
_workers = 0


def activity():
    with _activity_lock:
        return {"requests": _requests, "background_workers": _workers}


def tracked_thread(*args, **kwargs):
    """Register before start, so drain cannot miss a queued daemon writer."""
    if not enabled():
        return threading.Thread(*args, **kwargs)

    class TrackedThread(threading.Thread):
        def start(self):
            global _workers
            with _activity_lock:
                _workers += 1
            try:
                super().start()
            except BaseException:
                with _activity_lock:
                    _workers -= 1
                raise

        def run(self):
            global _workers
            try:
                super().run()
            finally:
                with _activity_lock:
                    _workers -= 1

    return TrackedThread(*args, **kwargs)


def enabled():
    return os.environ.get("MCR_PRIVATE_HOSTED") == "1"


def control_dir():
    return Path(os.environ.get("MCR_CONTROL_DIR", "/run/mcr"))


def profile():
    return os.environ.get("MCR_HOSTED_PROFILE", "synthetic")


def admission_ready():
    root = control_dir()
    operator_fence = Path(os.getenv("MCR_OPERATOR_FENCE", "/etc/mcr/operator-fenced"))
    return not operator_fence.exists() and not (root / "fenced").exists() and (root / "armed").is_file()


def service_authorized(unit):
    try:
        record = __import__('json').loads((control_dir() / 'armed').read_text())
        return unit in record.get('services', [])
    except (OSError, ValueError, AttributeError):
        return False


@contextmanager
def writer_lease():
    """Shared lifetime lease; snapshot requires its exclusive counterpart.

    Detached finalizers must obtain their own lease, since Popen closes fds.
    Admission is rechecked after acquiring to close the fence/lease race.
    """
    if not enabled():
        yield
        return
    root = control_dir()
    root.mkdir(parents=True, exist_ok=True)
    with (root / "writers.lock").open("a") as handle:
        fcntl.flock(handle, fcntl.LOCK_SH | fcntl.LOCK_NB)
        if profile() not in {"canonical", "rehearsal"} or not admission_ready():
            raise RuntimeError("hosted writers are not armed or are fenced")
        yield


class HostedRequestGuard:
    """Tailscale ACL is authentication; this marker prevents browser CSRF.

    No identity or access decision relies on client-supplied forwarded headers.
    Synthetic mode deliberately exposes only health, preventing paid GETs too.
    """
    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http" or not enabled():
            return await self.app(scope, receive, send)
        headers = {k.decode().lower(): v.decode() for k, v in scope.get("headers", [])}
        hosts = {v.strip().lower() for v in os.environ.get("MCR_ALLOWED_HOSTS", "").split(",") if v.strip()}
        origins = {v.strip() for v in os.environ.get("MCR_ALLOWED_ORIGINS", "").split(",") if v.strip()}
        origin = headers.get("origin")
        peer = (scope.get("client") or ("", 0))[0]
        reason, status = None, 403
        if peer not in {"127.0.0.1", "::1"} or headers.get("host", "").lower() not in hosts:
            reason = "Private hosted request rejected"
        elif origin is not None and origin not in origins:
            reason = "Origin rejected"
        elif headers.get("sec-fetch-site") == "cross-site":
            reason = "Cross-site request rejected"
        elif scope.get("path") != "/api/health":
            if headers.get("x-mcr-operator-request") != "1":
                reason = "Operator request marker required"
            elif scope.get("path") != "/api/hosted/quiescence" and (profile() not in {"canonical", "rehearsal"} or not admission_ready()):
                reason, status = "Hosted actions unavailable: synthetic, unarmed, or fenced", 503
        if reason:
            from starlette.responses import JSONResponse
            return await JSONResponse({"detail": reason}, status_code=status)(scope, receive, send)
        if scope.get("path") in {"/api/health", "/api/hosted/quiescence"}:
            return await self.app(scope, receive, send)
        global _requests
        with _activity_lock:
            _requests += 1
        try:
            return await self.app(scope, receive, send)
        finally:
            with _activity_lock:
                _requests -= 1
