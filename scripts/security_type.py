#!/usr/bin/env python3
"""Security-type classification — teach the system what a fund is.

Phase 0.2 of the 2026-07-10 remediation (approved after the fleet-freeze
audit): closed-end funds entered every desk's universe through the NASDAQ
listings file (which flags ETFs but not CEFs) and the yfscreen "equity" type,
then out-scored operating companies on value_timing/volatility in chop.
Nothing anywhere checked what an instrument IS.

Two detection stages, layered by what data is available:
  - name stage (exchange files, screener rows): conservative word-boundary
    patterns. "Fund" as a word is decisive; "Trust" alone is NOT (that's a
    REIT naming convention) — it only counts alongside investment-company
    vocabulary. ECPG ("Encore Capital Group") and "Essex Property Trust"
    must pass; "BlackRock MuniYield Quality Fund" must not.
  - info stage (scan prescreen, where .info is prewarmed): legalType /
    quoteType / fundFamily are near-definitive and catch fund-named-as-Trust
    cases the name stage deliberately lets through (e.g. "The Gabelli
    Multimedia Trust").

Per-desk escape hatch: config `universe.allow_funds: ["TICK", ...]`.
"""
import json
import os
import re
import threading
from pathlib import Path
from typing import Optional

# Word-boundary name signals. Deliberately narrow — false positives here
# would silently blind desks to real operating companies.
_NAME_FUND = re.compile(
    r"\bFUNDS?\b|\bCLOSED[- ]?END\b|\bETF\b|\bETN\b|\bMUNIYIELD\b|\bMUNIVEST\b|\bMUNIHOLDINGS\b",
    re.IGNORECASE,
)
# "Trust" counts only next to investment-company vocabulary, so REITs
# ("Essex Property Trust", "Office Properties Income Trust") survive.
_NAME_TRUST_FUND = re.compile(
    r"\bTRUST\b.*\b(MUNICIPAL|INVESTMENT|CLOSED)\b|\b(MUNICIPAL|INVESTMENT|CLOSED)\b.*\bTRUST\b",
    re.IGNORECASE,
)

_FUND_QUOTE_TYPES = {"ETF", "MUTUALFUND", "MONEYMARKET", "CLOSEDEND"}

# Yahoo describes every CEF's business as "…is a closed-ended equity/fixed
# income mutual fund launched by…" while real asset managers read "is a
# publicly owned investment manager". Verified on live .info 2026-07-10:
# GGT/BHK/GUT/GAB all carry quoteType=EQUITY and NO fundFamily — the summary
# is the only reliable signal for Trust-named CEFs.
_SUMMARY_FUND = re.compile(
    r"\bCLOSED-?\s?END(?:ED)?\b|\bMUTUAL FUND\b|\bEXCHANGE[- ]TRADED FUND\b|\bFUND OF FUNDS\b",
    re.IGNORECASE,
)

# These are securities that can look like ordinary Yahoo ``EQUITY`` rows but
# do not meet a common-stock mandate. Keep symbol tests deliberately narrow so
# class-share tickers such as BRK-B are not mistaken for derivatives.
_NON_COMMON_NAME = re.compile(
    r"\bPREFERRED\b|\bPFD\b|\bWARRANTS?\b|\bRIGHTS?\b|\bUNITS?\b|\bDEPOSITARY SHARES?\b",
    re.IGNORECASE,
)
_NON_COMMON_QUOTE_TYPES = {"PREFERRED", "WARRANT", "RIGHT", "UNIT"}
_NON_COMMON_SYMBOL = re.compile(r"(?:[-/.](?:W|WS|U|R))$", re.IGNORECASE)


# ── sticky blocklist ──────────────────────────────────────────────────────────
# The .info prewarm is capped and shuffled, so the info-stage verdict for a
# Trust-named CEF flip-flops between scans (GGT/GUT observed live 2026-07-10).
# Verdicts are therefore made STICKY: once any stage catches a ticker, it is
# recorded here and blocked deterministically ever after. Reversible via the
# per-desk allowlist, which always wins.

def _blocklist_path() -> Path:
    return Path(os.environ.get("MCR_DATA_DIR")
                or (Path(__file__).parent.parent / "data")) / "fund_blocklist.json"


_bl_lock = threading.Lock()
_bl_cache: Optional[set] = None


def load_blocklist() -> set:
    global _bl_cache
    with _bl_lock:
        if _bl_cache is None:
            try:
                _bl_cache = {str(t).upper() for t in
                             json.loads(_blocklist_path().read_text()).get("tickers", [])}
            except (OSError, json.JSONDecodeError, AttributeError):
                _bl_cache = set()
        return set(_bl_cache)


def record_fund(ticker: str) -> None:
    """Persist a fund verdict so it survives prewarm-window luck."""
    global _bl_cache
    t = str(ticker).upper()
    bl = load_blocklist()
    if t in bl:
        return
    bl.add(t)
    p = _blocklist_path()
    try:
        p.parent.mkdir(parents=True, exist_ok=True)
        tmp = p.with_suffix(".tmp")
        tmp.write_text(json.dumps({"tickers": sorted(bl)}, indent=1))
        tmp.replace(p)
        with _bl_lock:
            _bl_cache = bl
    except OSError as e:
        print(f"[security_type] blocklist write failed (non-fatal): {e}")


def is_fund_like(ticker: str, name: Optional[str] = None, info: Optional[dict] = None,
                 allowlist: Optional[set] = None,
                 blocklist: Optional[set[str]] = None) -> bool:
    """True if this instrument looks like a fund/trust vehicle rather than
    an operating company. Missing data is never treated as fund-like."""
    if allowlist and ticker and ticker.upper() in {str(t).upper() for t in allowlist}:
        return False

    # None retains the live persistent blocklist. An explicit snapshot lets
    # read-only shadow evaluation avoid ambient production state.
    if ticker and str(ticker).upper() in (load_blocklist() if blocklist is None else
                                            {str(t).upper() for t in blocklist}):
        return True

    if name:
        if _NAME_FUND.search(name) or _NAME_TRUST_FUND.search(name):
            return True

    if info:
        qt = str(info.get("quoteType") or "").upper()
        if qt and qt in _FUND_QUOTE_TYPES:
            return True
        legal = str(info.get("legalType") or "").lower()
        if "investment" in legal or "closed-end" in legal or "closed end" in legal:
            return True
        if info.get("fundFamily"):
            return True
        # yfinance fund pages carry a Morningstar-style `category` and no sector
        if info.get("category") and not info.get("sector"):
            return True
        summary = str(info.get("longBusinessSummary") or "")[:300]
        if summary and _SUMMARY_FUND.search(summary):
            return True
        long_name = info.get("longName") or info.get("shortName")
        if long_name and (_NAME_FUND.search(str(long_name)) or _NAME_TRUST_FUND.search(str(long_name))):
            return True

    return False


def is_disallowed_instrument(
    ticker: str,
    *,
    name: Optional[str] = None,
    info: Optional[dict] = None,
    allowed_security_types: Optional[set[str]] = None,
    blocklist: Optional[set[str]] = None,
) -> bool:
    """Return whether a security misses a common-stock/ETF universe mandate.

    Legacy desks pass no ETF allowance and retain the former ``is_fund_like``
    behavior. A desk that explicitly permits ETFs still excludes CEFs and
    equity-shaped preferreds, warrants, rights, and units.
    """
    allowed = {str(value).strip().lower() for value in (allowed_security_types or set())}
    info = info or {}
    symbol = str(ticker or "").strip().upper()
    display_name = str(name or info.get("longName") or info.get("shortName") or "")
    quote_type = str(info.get("quoteType") or "").upper()

    if quote_type in _NON_COMMON_QUOTE_TYPES:
        return True
    if _NON_COMMON_SYMBOL.search(symbol) or _NON_COMMON_NAME.search(display_name):
        return True
    if allowed:
        if quote_type == "ETF":
            return "etf" not in allowed
        if quote_type and quote_type != "EQUITY":
            return True
    return is_fund_like(symbol, name=display_name, info=info, blocklist=blocklist)
