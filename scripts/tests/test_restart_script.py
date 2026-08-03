#!/usr/bin/env python3
"""`restart.sh` must launch detached services/catch-up and then EXIT.

Static assertions only — this never runs the script, because doing so would
kill the operator's live API, Telegram bot and dashboard. What it pins are the
properties whose loss caused the observed hang, plus the localhost-only binds
that must survive any future edit to this file.
"""
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

REPO = Path(__file__).resolve().parent.parent.parent
SCRIPT = REPO / "restart.sh"


def _src() -> str:
    return SCRIPT.read_text()


# ── the hang ───────────────────────────────────────────────────────────────

def test_every_curl_is_time_bounded():
    """An unbounded curl to a still-starting Vite blocked the script forever.

    The services were already up; the script just never returned. Every curl
    must cap a single stalled request.
    """
    unbounded = [ln.strip() for ln in _src().splitlines()
                 if "curl" in ln and "--max-time" not in ln
                 and not ln.strip().startswith("#")]
    assert not unbounded, f"curl without --max-time: {unbounded}"


def test_readiness_wait_is_bounded():
    """The retry loop must terminate rather than poll forever."""
    src = _src()
    assert "tries" in src and re.search(r"tries.*-lt\s+\d+", src), \
        "readiness loop needs a bounded retry count"


def _logical_lines(src: str) -> list:
    """Join shell line-continuations so a wrapped command reads as one line."""
    return src.replace("\\\n", " ").splitlines()


def test_background_services_do_not_inherit_stdin():
    """A child holding the caller's pipe keeps the reader waiting after exit."""
    launches = [ln for ln in _logical_lines(_src())
                if "nohup" in ln and not ln.strip().startswith("#")]
    assert len(launches) == 4, (
        f"expected three services plus maintenance catch-up, got {len(launches)}"
    )
    for ln in launches:
        assert "< /dev/null" in ln, f"stdin not detached: {ln.strip()}"


def test_services_are_disowned():
    src = _src()
    assert src.count("disown") >= 4, "each service and catch-up must be disowned"


def test_script_exits_explicitly():
    assert re.search(r"^exit \$?\w+", _src(), re.M), \
        "script must end with an explicit exit"


def test_script_does_not_wait_on_the_services():
    """A bare `wait` would block for the lifetime of the services."""
    for ln in _src().splitlines():
        stripped = ln.strip()
        if stripped.startswith("#"):
            continue
        assert not re.match(r"^wait(\s+\$|\s*$)", stripped), \
            f"blocking wait on services: {stripped}"


# ── the security properties that must not regress ──────────────────────────

def test_api_binds_localhost_only():
    """audit 9.1 — the API has no auth; 0.0.0.0 hands the LAN every money route."""
    src = _src()
    assert "--host 127.0.0.1" in src
    assert "0.0.0.0" not in src
    assert not re.search(r"--host\s+(?!127\.0\.0\.1)", src), \
        "uvicorn bound to something other than 127.0.0.1"


def test_vite_is_not_given_a_host_override():
    """Vite's bind comes from dashboard/vite.config.ts `server.host`.

    A `--host` flag here would silently override it and re-expose the proxy
    that fronts the unauthenticated API.
    """
    src = _src()
    assert "npm run dev" in src
    assert "--host" not in src.split("npm run dev")[1].split("\n")[0]


def test_vite_config_still_pins_localhost():
    cfg = (REPO / "dashboard" / "vite.config.ts").read_text()
    # Strip comments first. The file documents the hazard in prose ("`host:
    # true` binds all interfaces"), so a naive scan of the raw text reports a
    # breach that is actually the warning against it.
    code = re.sub(r"//[^\n]*", "", cfg)
    code = re.sub(r"/\*.*?\*/", "", code, flags=re.S)
    assert re.search(r'host:\s*["\']127\.0\.0\.1["\']', code), \
        "vite.config.ts must pin server.host to 127.0.0.1"
    assert not re.search(r"host:\s*true", code), \
        "server.host: true binds all interfaces"


# ── behaviour preserved ────────────────────────────────────────────────────

def test_all_three_services_launch_with_social_enabled():
    src = _src()
    for needle in ("uvicorn api.main:app", "scripts/telegram_bot.py", "npm run dev"):
        assert needle in src, f"missing service launch: {needle}"
    assert "DISABLE_SOCIAL=true" not in src
    assert src.count("env -u DISABLE_SOCIAL") >= 3


def test_bot_log_path_unchanged():
    assert "cron/logs/telegram_bot.log" in _src()
