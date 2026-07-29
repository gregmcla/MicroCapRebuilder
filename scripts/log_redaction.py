#!/usr/bin/env python3
"""Keep the Telegram bot token out of every log line.

`python-telegram-bot` talks to `https://api.telegram.org/bot<TOKEN>/<method>`,
and `httpx` logs each request at INFO with the full URL. The result was a
1.2 MB `cron/logs/telegram_bot.log` carrying the live bot token on every line,
once per poll — plaintext on disk, and one careless log paste from disclosure.

The fix is a logging FILTER rather than a quieter logger, because silencing
`httpx` would also lose the request telemetry that makes the bot debuggable.
Redaction keeps the line and removes only the secret.

Two design points that are load-bearing:

  * The filter is attached to HANDLERS, not to loggers. A filter on a logger
    only sees records logged directly to it — records propagating up from
    `httpx` to the root logger bypass the root logger's own filters entirely.
    Handler filters see everything that actually gets written, which is the
    only place the guarantee can be made.
  * Both `record.msg` AND `record.args` are scrubbed. httpx logs via
    `log.info('HTTP Request: %s %s "%s"', method, url, ...)`, so the token
    arrives in the ARGS, not the format string. Scrubbing only `msg` would
    look correct, pass a careless test, and redact nothing in production.

The pattern is deliberately shape-based (`bot<digits>:<secret>`) rather than a
comparison against the configured token: it redacts a leaked token from a
DIFFERENT bot, an old token still in a stale env, and one that arrives before
`TELEGRAM_BOT_TOKEN` is read. Matching only the known value would miss all
three, and would need the secret in memory to do it.
"""
from __future__ import annotations

import logging
import os
import re
from typing import Optional

#: Telegram tokens are `<bot_id>:<35-char secret>`. Anchored on the literal
#: `bot` prefix that appears in every API URL, so ordinary text containing a
#: colon is untouched. The secret alphabet is base64url; 20+ is a floor well
#: below the real 35 so a format change does not silently stop matching.
_URL_TOKEN_RE = re.compile(r"(bot)(\d{5,}:[A-Za-z0-9_\-]{20,})")

#: A bare token outside a URL — e.g. an exception repr or a config dump.
_BARE_TOKEN_RE = re.compile(r"\b(\d{5,}:[A-Za-z0-9_\-]{20,})\b")

REDACTED = "<REDACTED>"

TOKEN_ENV = "TELEGRAM_BOT_TOKEN"


def redact(text: str) -> str:
    """Replace any Telegram bot token in `text`. Non-str passes through."""
    if not isinstance(text, str):
        return text
    out = _URL_TOKEN_RE.sub(lambda m: m.group(1) + REDACTED, text)
    out = _BARE_TOKEN_RE.sub(REDACTED, out)
    # Belt and braces: if the configured token is set and somehow shaped
    # differently than the pattern above expects, remove it verbatim too.
    configured = os.environ.get(TOKEN_ENV) or ""
    if len(configured) >= 8 and configured in out:
        out = out.replace(configured, REDACTED)
    return out


def redact_arg(value):
    """Redact a single log ARG, which is very often not a string.

    `log.error("call failed: %s", exc)` passes an EXCEPTION object; the token
    only appears once logging calls `str()` on it during formatting. Returning
    non-strings untouched (the obvious implementation) therefore leaks exactly
    the case most likely to carry a full request URL — a failed API call.

    The original object is returned unchanged when its string form holds no
    token, so `%d`/`%f` args keep their type and formatting semantics; only an
    arg that actually contains a secret is replaced, by its redacted text.
    """
    if isinstance(value, str):
        return redact(value)
    try:
        rendered = str(value)
    except Exception:
        return value
    cleaned = redact(rendered)
    return cleaned if cleaned != rendered else value


class RedactingFilter(logging.Filter):
    """Scrubs tokens from a record on its way to a handler.

    Returns True always — this filter censors, it never drops. A dropped
    record would turn a secret-handling bug into missing telemetry, which is
    how the leak went unnoticed for as long as it did.
    """

    def filter(self, record: logging.LogRecord) -> bool:  # noqa: A003
        if isinstance(record.msg, str):
            record.msg = redact(record.msg)
        if record.args:
            if isinstance(record.args, dict):
                record.args = {k: redact_arg(v) for k, v in record.args.items()}
            elif isinstance(record.args, tuple):
                record.args = tuple(redact_arg(a) for a in record.args)
        # An exception attached via exc_info is rendered by the FORMATTER, long
        # after this filter runs, so its traceback text cannot be scrubbed here.
        # Record that risk explicitly rather than implying coverage: callers
        # logging a Telegram failure should pass the exception as an ARG
        # (`log.error("...: %s", e)`), which IS covered above.
        return True


def install(logger: Optional[logging.Logger] = None) -> int:
    """Attach the filter to every handler of `logger` (default: root).

    Idempotent — calling it twice does not stack filters. Returns the number
    of handlers now carrying it, so a caller can assert it actually attached
    to something rather than silently protecting nothing.
    """
    target = logger if logger is not None else logging.getLogger()
    attached = 0
    for handler in target.handlers:
        if not any(isinstance(f, RedactingFilter) for f in handler.filters):
            handler.addFilter(RedactingFilter())
        attached += 1
    return attached
