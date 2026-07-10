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
import re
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


def is_fund_like(ticker: str, name: Optional[str] = None, info: Optional[dict] = None,
                 allowlist: Optional[set] = None) -> bool:
    """True if this instrument looks like a fund/trust vehicle rather than
    an operating company. Missing data is never treated as fund-like."""
    if allowlist and ticker and ticker.upper() in {str(t).upper() for t in allowlist}:
        return False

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
