#!/usr/bin/env python3
"""What is known about a stock at the moment it is bought.

A BUY row in ``transactions.csv`` carries two facts about the stock as it stood
at the buy: ``heat_at_entry`` (how much retail attention it had: COLD, WARM,
HOT or SPIKING) and ``market_cap_at_entry_m`` (its market value in $ millions).
The DNA genome reads both to score how "catalyst-hunting" a desk really is.

Both are fetched BEFORE the desk lock is taken, so the book write never waits on
the network. One Yahoo ``.info`` call per bought ticker and one ApeWisdom call
run on daemon threads against a single shared deadline. A call that fails or
answers late is simply absent: the column is written blank. A blank is the
honest answer for "not known"; a guessed value would be worse than none, and a
trade never waits on, or fails for, either column.

SELL rows get neither: both columns describe the entry.
"""

from __future__ import annotations

import math
import os
import threading
import time
from dataclasses import dataclass, field

from logging_setup import get_logger

_log = get_logger(__name__)

DEADLINE_S = 10.0

HEAT_COLUMN = "heat_at_entry"
MARKET_CAP_COLUMN = "market_cap_at_entry_m"
ENTRY_COLUMNS = (HEAT_COLUMN, MARKET_CAP_COLUMN)


@dataclass
class BuyFacts:
    """Answers that arrived before the deadline. A missing key means unknown."""

    info: dict[str, dict] = field(default_factory=dict)  # ticker -> yfinance .info
    heat: dict[str, str] = field(default_factory=dict)   # ticker -> COLD/WARM/HOT/SPIKING


def sector_from_info(info: dict | None) -> str:
    """The sector Yahoo reports, "ETF" for a fund with none, else blank."""
    info = info or {}
    sector = (info.get("sector") or "").strip()
    if sector:
        return sector
    # ETFs/SPACs carry no GICS sector; stamp that explicitly so the field is not empty.
    if (info.get("quoteType") or "").upper() == "ETF":
        return "ETF"
    return ""


def market_cap_m_from_info(info: dict | None) -> float | None:
    """Yahoo ``marketCap`` in $ millions (2 decimals); None if missing or not positive."""
    try:
        cap = float((info or {}).get("marketCap"))
    except (TypeError, ValueError):
        return None
    if not math.isfinite(cap) or cap <= 0:
        return None
    return round(cap / 1_000_000.0, 2)


def fetch_buy_facts(tickers: list[str], deadline_s: float | None = None) -> BuyFacts:
    """Fetch Yahoo ``.info`` for each ticker and the ApeWisdom rank map, concurrently.

    Python cannot cancel a running call, so a slow one is abandoned rather than
    waited on. Daemon threads never hold the process open, and this function
    returns by the deadline whatever the network does. Never raises.
    """
    deadline_s = DEADLINE_S if deadline_s is None else deadline_s
    tickers = sorted({str(t).upper() for t in tickers if t})
    if not tickers:
        return BuyFacts()

    info: dict[str, dict] = {}
    rank_map: dict[str, dict] = {}

    def lookup_info(ticker: str) -> None:
        try:
            from price_layer import company_info
            answer = company_info(ticker)
            if isinstance(answer, dict) and answer:
                info[ticker] = answer
        except Exception as exc:
            _log.warning("entry info lookup failed for %s: %s", ticker, exc)

    def lookup_heat() -> None:
        try:
            from social_sentiment import fetch_ape_rank_map
            answer = fetch_ape_rank_map()
            # ApeWisdom always lists a top 100. An empty list is a failed read,
            # not "nothing is trending": taking it as COLD would invent a value.
            if answer:
                rank_map.update(answer)
        except Exception as exc:
            _log.warning("entry heat lookup failed: %s", exc)

    threads = [threading.Thread(target=lookup_info, args=(t,), daemon=True, name=f"entry-info-{t}")
               for t in tickers]
    # DISABLE_SOCIAL is the existing switch for every ApeWisdom call.
    if not os.environ.get("DISABLE_SOCIAL"):
        threads.append(threading.Thread(target=lookup_heat, daemon=True, name="entry-heat"))
    for thread in threads:
        thread.start()
    deadline = time.monotonic() + deadline_s
    for thread in threads:
        thread.join(max(0.0, deadline - time.monotonic()))
    late = [thread.name for thread in threads if thread.is_alive()]
    if late:
        _log.warning("entry lookups still running after %.0fs, recorded blank: %s",
                     deadline_s, ", ".join(late))

    facts = BuyFacts()
    for ticker in tickers:
        if f"entry-info-{ticker}" not in late and ticker in info:
            facts.info[ticker] = dict(info[ticker])
    if "entry-heat" not in late and rank_map:
        from social_sentiment import classify_heat
        # A ticker absent from the top-100 list is COLD by the same definition
        # the watchlist uses (unranked = COLD).
        for ticker in tickers:
            facts.heat[ticker] = classify_heat((rank_map.get(ticker) or {}).get("rank"))
    return facts


def entry_columns(ticker: str, facts: BuyFacts | None) -> dict:
    """The two ledger cells for a BUY of ``ticker``; "" for anything not known."""
    ticker = str(ticker).upper()
    facts = facts or BuyFacts()
    cap = market_cap_m_from_info(facts.info.get(ticker))
    return {
        HEAT_COLUMN: facts.heat.get(ticker, ""),
        MARKET_CAP_COLUMN: cap if cap is not None else "",
    }
