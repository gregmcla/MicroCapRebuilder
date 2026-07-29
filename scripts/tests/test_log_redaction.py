#!/usr/bin/env python3
"""The bot token must never reach a log line.

Every token in this file is a FAKE sentinel with an obviously-not-real secret.
The real token is never read, imported, printed, or asserted against — a test
that needed the live secret to prove the secret is hidden would defeat itself.

The sentinel is shaped exactly like a real Telegram token
(`<bot_id>:<35 base64url chars>`) because the redactor is shape-based; a
placeholder like "xyz" would pass without exercising the pattern at all.
"""
import logging
import sys
from io import StringIO
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import pytest

import log_redaction

#: Fake. Real tokens are `<digits>:<35 chars>`; this matches that shape so the
#: regex is genuinely exercised, and the secret half spells out what it is.
FAKE_TOKEN = "1234567890:AAFAKEfakeFAKEsentinelNOTaREALtoken1"
FAKE_URL = f"https://api.telegram.org/bot{FAKE_TOKEN}/getUpdates"

#: The distinctive half of the sentinel. Asserting on this rather than the
#: whole token catches a partial redaction that left the secret behind.
SECRET_PART = "AAFAKEfakeFAKEsentinelNOTaREALtoken1"


@pytest.fixture
def captured():
    """A root handler writing to a buffer, with the redactor installed."""
    root = logging.getLogger()
    stream = StringIO()
    handler = logging.StreamHandler(stream)
    handler.setFormatter(logging.Formatter("%(message)s"))
    prev_handlers, prev_level = root.handlers[:], root.level
    root.handlers = [handler]
    root.setLevel(logging.INFO)
    log_redaction.install()
    try:
        yield stream
    finally:
        root.handlers, root.level = prev_handlers, prev_level


# ── the unit ───────────────────────────────────────────────────────────────

def test_redacts_token_inside_an_api_url():
    out = log_redaction.redact(FAKE_URL)
    assert SECRET_PART not in out
    assert FAKE_TOKEN not in out
    assert out == f"https://api.telegram.org/bot{log_redaction.REDACTED}/getUpdates"


def test_redacts_a_bare_token_outside_a_url():
    out = log_redaction.redact(f"auth failed for {FAKE_TOKEN} retrying")
    assert SECRET_PART not in out
    assert log_redaction.REDACTED in out


def test_leaves_ordinary_text_alone():
    for benign in ("HTTP Request: GET https://example.com/health",
                   "ratio 3:1", "12:30:45 [INFO] scan complete",
                   "bot started", ""):
        assert log_redaction.redact(benign) == benign


def test_non_string_passes_through():
    for value in (None, 42, 3.5, ["a"], {"k": "v"}):
        assert log_redaction.redact(value) is value


# ── the guarantee: nothing reaches captured log output ─────────────────────

def test_token_in_the_format_string_never_reaches_output(captured):
    logging.getLogger("anything").info(FAKE_URL)
    assert SECRET_PART not in captured.getvalue()


def test_token_in_LOG_ARGS_never_reaches_output(captured):
    """This is the case that matters.

    httpx logs `('HTTP Request: %s %s "%s"', method, url, status)` — the token
    arrives in ARGS, not in the format string. A redactor that only scrubbed
    `record.msg` would pass the previous test and leak in production.
    """
    logging.getLogger("httpx").info(
        'HTTP Request: %s %s "%s"', "POST", FAKE_URL, "HTTP/1.1 200 OK")
    output = captured.getvalue()
    assert SECRET_PART not in output
    assert FAKE_TOKEN not in output
    assert "HTTP Request: POST" in output, "redaction must not drop the line"
    assert log_redaction.REDACTED in output


def test_token_in_dict_args_never_reaches_output(captured):
    logging.getLogger("x").info("calling %(url)s", {"url": FAKE_URL})
    assert SECRET_PART not in captured.getvalue()


def test_a_propagated_record_from_a_child_logger_is_redacted(captured):
    """Filters on the root LOGGER would miss this; handler filters catch it."""
    child = logging.getLogger("telegram.request.httpx.deep")
    child.propagate = True
    child.info("POST %s", FAKE_URL)
    assert SECRET_PART not in captured.getvalue()


def test_exception_text_carrying_a_token_is_redacted(captured):
    try:
        raise RuntimeError(f"401 Unauthorized for {FAKE_URL}")
    except RuntimeError as e:
        logging.getLogger("x").error("bot call failed: %s", e)
    assert SECRET_PART not in captured.getvalue()


def test_configured_env_token_is_redacted_even_if_oddly_shaped(captured, monkeypatch):
    """Fallback path: an exact-match scrub of whatever TELEGRAM_BOT_TOKEN holds."""
    odd = "not-a-normal-shaped-token-value-xyz"
    monkeypatch.setenv(log_redaction.TOKEN_ENV, odd)
    logging.getLogger("x").info("using %s", odd)
    assert odd not in captured.getvalue()
    assert log_redaction.REDACTED in captured.getvalue()


# ── install() behaviour ────────────────────────────────────────────────────

def test_install_is_idempotent():
    root = logging.getLogger()
    handler = logging.StreamHandler(StringIO())
    prev = root.handlers[:]
    root.handlers = [handler]
    try:
        log_redaction.install()
        log_redaction.install()
        n = sum(isinstance(f, log_redaction.RedactingFilter)
                for f in handler.filters)
        assert n == 1, f"filter stacked {n} times"
    finally:
        root.handlers = prev


def test_install_reports_how_many_handlers_it_covered():
    root = logging.getLogger()
    prev = root.handlers[:]
    root.handlers = [logging.StreamHandler(StringIO()),
                     logging.StreamHandler(StringIO())]
    try:
        assert log_redaction.install() == 2
    finally:
        root.handlers = prev


# ── the entry points actually install it ───────────────────────────────────

def test_telegram_bot_installs_redaction_before_polling():
    src = (Path(__file__).resolve().parent.parent / "telegram_bot.py").read_text()
    # Module level (column 0), so it runs at import — before any Telegram call
    # can emit a request log. Inside a function it could be reached too late.
    assert "\nlog_redaction.install()\n" in src, \
        "redaction must be installed at module level, not inside a function"
    assert src.index("log_redaction.install()") < src.index("run_polling"), \
        "redaction must be installed before polling starts"


def test_telegram_notifier_installs_redaction():
    src = (Path(__file__).resolve().parent.parent / "telegram_notifier.py").read_text()
    assert "log_redaction.install()" in src
