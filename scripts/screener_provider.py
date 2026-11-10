#!/usr/bin/env python3
"""
screener_provider.py — Universe building via yfscreen (Yahoo Finance screener).

Replaces the broken ETF-holdings approach (yfinance top-10 truncation) with
full result sets from yfscreen.
"""

import json
import os
import re
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Optional

import pandas as pd

from cache_layer import TTL, cache_key, get_logger
_SCREENER_MODEL = "claude-sonnet-4-6"
from yfscreen import create_query, create_payload, get_session, process_cols

DATA_DIR = Path(__file__).parent.parent / "data"

_screener_log = get_logger("screener")
_refinement_log = get_logger("refinement")

# Hash files older than this get swept on every call. Keeps the per-portfolio
# cache directory from growing unbounded as filters drift over time.
_HASH_FILE_RETENTION_SECONDS = 7 * 86_400  # 7 days
_SCREENER_CONNECT_TIMEOUT_SECONDS = 5
_SCREENER_READ_TIMEOUT_SECONDS = 30
_SCREENER_API_URL = "https://query1.finance.yahoo.com/v1/finance/screener"

# Yahoo's screener returns ZERO rows for an `industry` filter whose value
# contains " - " (observed 2026-11-07 and again 2026-11-09: "Insurance - Life",
# "Insurance - Property & Casualty", "Software - Application" all return 0 while
# "Insurance Brokers" returns 30; no spelling of the dash works). Those names
# can still be matched from each company's own record, so a desk that names a
# dashed industry screens by SECTOR and keeps the companies whose
# `.info["industry"]` is one of the dashed names it asked for. This applies to
# every desk (Greg, 2026-11-09): a desk that names one now gets companies where
# it used to get none, so its candidate list changes.
_DASHED = " - "
# Sector of each dashed industry (Morningstar taxonomy as Yahoo serves it; the
# same 31 names in yfinance's live sector pages and yfscreen's industry.csv).
# `yahoo_taxonomy` reads that csv; a test checks the two agree.
DASHED_INDUSTRY_SECTOR = {
    "Beverages - Brewers": "Consumer Defensive",
    "Beverages - Non-Alcoholic": "Consumer Defensive",
    "Beverages - Wineries & Distilleries": "Consumer Defensive",
    "Banks - Diversified": "Financial Services",
    "Banks - Regional": "Financial Services",
    "Insurance - Diversified": "Financial Services",
    "Insurance - Life": "Financial Services",
    "Insurance - Property & Casualty": "Financial Services",
    "Insurance - Reinsurance": "Financial Services",
    "Insurance - Specialty": "Financial Services",
    "Drug Manufacturers - General": "Healthcare",
    "Drug Manufacturers - Specialty & Generic": "Healthcare",
    "REIT - Diversified": "Real Estate",
    "REIT - Healthcare Facilities": "Real Estate",
    "REIT - Hotel & Motel": "Real Estate",
    "REIT - Industrial": "Real Estate",
    "REIT - Mortgage": "Real Estate",
    "REIT - Office": "Real Estate",
    "REIT - Residential": "Real Estate",
    "REIT - Retail": "Real Estate",
    "REIT - Specialty": "Real Estate",
    "Real Estate - Development": "Real Estate",
    "Real Estate - Diversified": "Real Estate",
    "Software - Application": "Technology",
    "Software - Infrastructure": "Technology",
    "Utilities - Diversified": "Utilities",
    "Utilities - Independent Power Producers": "Utilities",
    "Utilities - Regulated Electric": "Utilities",
    "Utilities - Regulated Gas": "Utilities",
    "Utilities - Regulated Water": "Utilities",
    "Utilities - Renewable": "Utilities",
}
_LOCAL_INDUSTRY_WORKERS = 8
# One screen must not turn into an unbounded `.info` crawl: past this deadline
# the remaining names count as unresolved and the result is not cached.
_LOCAL_INDUSTRY_DEADLINE_SECONDS = 180


def uses_local_industry_filter(config: dict) -> bool:
    """True when the config names at least one dashed industry."""
    return any(_DASHED in str(name) for name in (config.get("industries") or []))


def get_data(payload: dict) -> pd.DataFrame:
    """Fetch one Yahoo screener page with explicit transport timeouts.

    yfscreen 0.1.2 performs the same POST without a timeout and converts every
    exception into an empty frame. A stuck socket can therefore hold MCR's
    market-data lock indefinitely. Keep its session, crumb, payload, and column
    normalization, but make network failure bounded and visible to the caller.
    """
    session = get_session()
    handle = session["handle"]
    for key, value in session["cookies"].items():
        handle.cookies.set(key, value)
    response = handle.post(
        _SCREENER_API_URL,
        params={
            "crumb": session["crumb"],
            "lang": "en-US",
            "region": "US",
            "formatted": "true",
            "corsDomain": "finance.yahoo.com",
        },
        json=payload,
        headers={
            "User-Agent": (
                "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                "AppleWebKit/537.36 (KHTML, like Gecko) "
                "Chrome/130.0.0.0 Safari/537.36"
            ),
        },
        timeout=(_SCREENER_CONNECT_TIMEOUT_SECONDS, _SCREENER_READ_TIMEOUT_SECONDS),
    )
    response.raise_for_status()
    result = response.json()
    quotes = result["finance"]["result"][0]["quotes"]
    if not quotes:
        return pd.DataFrame()
    return process_cols(pd.json_normalize(quotes))


def _filter_signature(config: dict) -> dict:
    """
    Pull just the screener filter fields out of config and normalize them.

    Used as input to cache_key(). Sorting `sectors` and `industries` makes the
    hash insensitive to list ordering — what matters is the *set* of filters,
    not the order they happen to appear in.
    """
    signature = {
        # Bumped when result-shaping filters change (2 = 2026-07-10 fund
        # exclusion) so pre-filter caches can never be served.
        "filter_version": 2,
        "sectors": sorted(config.get("sectors") or []),
        "industries": sorted(config.get("industries") or []),
        "market_cap_min": config.get("market_cap_min"),
        "market_cap_max": config.get("market_cap_max"),
        "region": config.get("region", "us"),
    }
    if uses_local_industry_filter(config):
        # A different screen from before, so a cache written by the old one
        # (plain industries only) must never be served for it. Configs with no
        # dashed industry keep their key.
        signature["local_industry_filter"] = True
    return signature


def _screener_cache_path(portfolio_id: str, key: str) -> Path:
    return DATA_DIR / "portfolios" / portfolio_id / f"screener_cache.{key}.json"


def _refinement_cache_path(portfolio_id: str, key: str) -> Path:
    return DATA_DIR / "portfolios" / portfolio_id / f"refinement_cache.{key}.json"


def _sweep_stale_cache_files(portfolio_id: str, prefix: str) -> int:
    """
    Remove `prefix.*.json` files older than _HASH_FILE_RETENTION_SECONDS.

    Each filter change creates a new hash file; without sweeping, the per-portfolio
    cache dir grows unbounded as users iterate on configs. Returns the number of
    files deleted (for logging).
    """
    portfolio_dir = DATA_DIR / "portfolios" / portfolio_id
    if not portfolio_dir.exists():
        return 0
    now = time.time()
    deleted = 0
    for f in portfolio_dir.glob(f"{prefix}.*.json"):
        try:
            if now - f.stat().st_mtime > _HASH_FILE_RETENTION_SECONDS:
                f.unlink(missing_ok=True)
                deleted += 1
        except OSError:
            pass
    return deleted


def build_screener_filters(config: dict) -> list:
    """
    Build yfscreen filter list from a config dict.

    Supported keys:
        sectors (list[str])      — OR'd eq filters on 'sector'
        industries (list[str])   — OR'd eq filters on 'industry'
        market_cap_min (int)     — lower bound of intradaymarketcap
        market_cap_max (int)     — upper bound of intradaymarketcap
        region (str)             — default "us"

    Returns list of yfscreen filter tuples.
    """
    filters = []

    region = config.get("region", "us")
    filters.append(["eq", ["region", region]])

    sectors = config.get("sectors") or []
    for sector in sectors:
        filters.append(["eq", ["sector", sector]])

    industries = config.get("industries") or []
    for industry in industries:
        filters.append(["eq", ["industry", industry]])

    cap_min = config.get("market_cap_min")
    cap_max = config.get("market_cap_max")
    if cap_min is not None and cap_max is not None:
        filters.append(["btwn", ["intradaymarketcap", cap_min, cap_max]])
    elif cap_min is not None:
        filters.append(["gt", ["intradaymarketcap", cap_min]])
    elif cap_max is not None:
        filters.append(["lt", ["intradaymarketcap", cap_max]])

    return filters


def filter_us_listed(tickers: list) -> list:
    """
    Remove non-US-listed tickers:
      - Symbols containing a dot (e.g., "BLD.TO")
      - Symbols with 5+ characters ending in F or Y (OTC ADRs, e.g., "CRWOF", "AVHNY")

    Returns filtered list preserving original order.
    """
    result = []
    for ticker in tickers:
        if "." in ticker:
            continue
        if len(ticker) >= 5 and ticker[-1].upper() in ("F", "Y"):
            continue
        result.append(ticker)
    return result


def _fetch_screen(config: dict) -> tuple:
    """One full Yahoo screen for `config`, paged to exhaustion.

    Returns ``(unique_us_tickers, fetch_failed, partial)``. No cache is read or
    written here. ``partial`` means a page failed after the first one, so the
    list is truncated; ``fetch_failed`` means any page failed.
    """
    # --- build query ---
    filters = build_screener_filters(config)
    query = create_query(filters)
    payload = create_payload(
        "equity",
        query,
        sort_field="intradaymarketcap",
        sort_type="DESC",
    )
    payload["size"] = 250

    all_tickers = []
    max_pages = 20
    _PAGE_SIZE = 250
    partial = False  # audit E5: set on a mid-pagination error → don't cache as complete
    fetch_failed = False

    for page in range(max_pages):
        payload["offset"] = page * _PAGE_SIZE
        try:
            df = get_data(payload)
        except Exception as e:
            print(f"[screener] Page {page} fetch error: {e}")
            fetch_failed = True
            if page > 0:
                partial = True  # we have some pages but the screen was cut short
            break

        if df is None or df.empty:
            break

        raw_page_count = len(df)  # audit 0.5: exhaustion is judged on RAW rows

        if "symbol" not in df.columns:
            print(f"[screener] Page {page}: no 'symbol' column in response")
            break

        # Yahoo's "equity" type includes closed-end funds; drop fund-like
        # rows using whatever identity columns this response carries.
        from security_type import is_fund_like
        name_col = next((c for c in ("longName", "shortName", "displayName") if c in df.columns), None)
        qt_col = "quoteType" if "quoteType" in df.columns else None
        page_tickers = []
        dropped_funds = 0
        for _, row in df.iterrows():
            sym = row.get("symbol")
            if not sym or (isinstance(sym, float)):
                continue
            info = {"quoteType": row.get(qt_col)} if qt_col else None
            if is_fund_like(str(sym), name=(str(row[name_col]) if name_col and row.get(name_col) else None), info=info):
                dropped_funds += 1
                continue
            page_tickers.append(str(sym))
        if dropped_funds:
            print(f"[screener] Page {page}: dropped {dropped_funds} fund-like rows")
        all_tickers.extend(page_tickers)

        # Exhaustion is judged on the RAW page row count, NOT the post-fund-filter
        # count (audit 0.5). The 2026-07-10 fund filter redefined page_tickers to
        # the filtered list but left this comparing it against the page size, so
        # ONE fund on a full page ended the screen — ACH's universe collapsed to
        # 106 of ~2557 available (96% loss).
        if raw_page_count < _PAGE_SIZE:
            break

    raw_count = len(all_tickers)
    filtered = filter_us_listed(all_tickers)
    # deduplicate while preserving order
    seen = set()
    unique = []
    for t in filtered:
        if t not in seen:
            seen.add(t)
            unique.append(t)

    print(f"[screener] {raw_count} raw → {len(unique)} US-listed unique tickers")
    return unique, fetch_failed, partial


def _fetch_industries(tickers: list) -> tuple:
    """``(ticker -> industry, tickers whose fetch failed)`` for names with no
    cached industry, via `.info`.

    Bounded: eight workers and one overall deadline. A name whose fetch raised
    or ran past the deadline is in the second set, and the screen is then not
    cached. A name Yahoo answers for but gives no industry is simply left out
    of the first (it matches nothing) and is not a failure. What was
    fetched is written back through `metadata_cache.save_info_cache`, the one
    locked, merging writer of the shared `.info` cache (the same call the scan's
    own prewarm makes), so a name is fetched once and the scan finds it later.
    """
    if not tickers:
        return {}, set()
    import metadata_cache
    from concurrent.futures import ThreadPoolExecutor, wait
    from price_layer import company_info

    pool = ThreadPoolExecutor(max_workers=_LOCAL_INDUSTRY_WORKERS)
    futures = {pool.submit(company_info, t): t for t in tickers}
    done, _pending = wait(futures, timeout=_LOCAL_INDUSTRY_DEADLINE_SECONDS)
    pool.shutdown(wait=False, cancel_futures=True)

    found: dict = {}
    records: dict = {}
    failed = {futures[future] for future in _pending}
    now_ts = time.time()
    for future in done:
        ticker = futures[future]
        try:
            info = future.result()
        except Exception as e:
            print(f"[screener] info fetch failed for {ticker}: {e}")
            failed.add(ticker)
            continue
        name = info.get("industry") if isinstance(info, dict) else None
        if name:
            found[ticker] = str(name)
            records[ticker] = (info, now_ts)
    if records:
        metadata_cache.save_info_cache(records)
    return found, failed


def _classify_by_industry(pool: list, wanted: set) -> tuple:
    """``(tickers whose industry is in wanted, count whose industry could not
    be fetched)``.

    Order follows `pool` (largest companies first). A cached record's industry
    is used whatever its age: industries change rarely, and the scan's own
    freshness rule governs fundamentals, not this label.
    """
    import metadata_cache

    cache = metadata_cache.load_info_cache()
    industry_of: dict = {}
    unknown: list = []
    for ticker in pool:
        name = metadata_cache.record_info(cache.get(str(ticker).upper())).get("industry")
        if name:
            industry_of[ticker] = str(name)
        else:
            unknown.append(ticker)
    fetched, failed = _fetch_industries(unknown)
    industry_of.update(fetched)
    unresolved = len(failed)
    return [t for t in pool if industry_of.get(t) in wanted], unresolved


def _screen_with_local_industries(config: dict) -> tuple:
    """The screen for a config that names a dashed industry.

    Non-dashed industries go to Yahoo exactly as before. Dashed ones are
    screened by their sector and kept when the company's own industry is one of
    the dashed names asked for. The server-side screen ANDs sectors with
    industries; `run_screen` has already added the sector of any named
    industry the desk did not list, so every known dashed name is searched.

    Returns ``(unique_tickers, fetch_failed, partial)`` like `_fetch_screen`; an
    unresolved industry counts as partial, so the result is not cached.
    """
    industries = [str(name) for name in (config.get("industries") or [])]
    plain = [name for name in industries if _DASHED not in name]
    dashed = [name for name in industries if _DASHED in name]
    sectors = list(config.get("sectors") or [])
    base = {k: config[k] for k in ("market_cap_min", "market_cap_max", "region") if k in config}

    found: list = []
    fetch_failed = False
    partial = False

    if plain:
        tickers, failed, cut = _fetch_screen({**base, "sectors": sectors, "industries": plain})
        found += tickers
        fetch_failed, partial = fetch_failed or failed, partial or cut

    wanted = []
    for name in dashed:
        sector = DASHED_INDUSTRY_SECTOR.get(name)
        if sector is None:
            print(f"[screener] '{name}' is not a known Yahoo industry — ignored")
        else:
            # An industry outside the desk's sectors is searched anyway (the
            # industry is the more specific statement); `run_screen` has
            # already added its sector and said so.
            wanted.append(name)

    if wanted:
        pool_sectors = sorted({DASHED_INDUSTRY_SECTOR[name] for name in wanted})
        pool, failed, cut = _fetch_screen({**base, "sectors": pool_sectors})
        fetch_failed, partial = fetch_failed or failed, partial or cut
        matched, unresolved = _classify_by_industry(pool, set(wanted))
        print(f"[screener] local industry filter: {len(matched)} of {len(pool)} "
              f"{'/'.join(pool_sectors)} names are in {', '.join(wanted)}"
              f"{f'; {unresolved} could not be fetched' if unresolved else ''}")
        found += matched
        if unresolved:
            partial = True

    seen = set()
    unique = []
    for ticker in found:
        if ticker not in seen:
            seen.add(ticker)
            unique.append(ticker)
    return unique, fetch_failed, partial


def translate_screener_names(config: dict) -> tuple:
    """``(config with Yahoo's names, names report or None)``.

    Each sector and industry goes through `yahoo_taxonomy`; a translated name
    then behaves exactly as if the config had held Yahoo's name (including the
    dashed-industry path), and an unmatched one is left out of the query. An
    already-exact config comes back with the same lists, so its cache key does
    not change. Yahoo ANDs sectors with industries, so a matched industry whose
    sector the desk did not list would silently return nothing; the industry is
    the more specific statement, so its sector is added to the query (and named
    in the report under `sector_added`). If Yahoo's list cannot be read, the
    config is used as written and the report is None.
    """
    import yahoo_taxonomy

    try:
        names = yahoo_taxonomy.resolve_names(
            config.get("sectors") or [], config.get("industries") or [])
    except yahoo_taxonomy.TaxonomyUnavailable as exc:
        print(f"[screener] Yahoo's sector and industry list is unavailable ({exc}); "
              f"screening with the names as written")
        return config, None
    translated = dict(config)
    translated["sectors"] = names["sectors"] + list(dict.fromkeys(
        item["sector"] for item in names["sector_added"]))
    translated["industries"] = names["industries"]
    return translated, {key: names[key] for key in ("translated", "unmatched", "sector_added")}


def _report_screener_names(names: Optional[dict], portfolio_id: Optional[str]) -> None:
    """Say each translation and miss once, and record them on the running scan."""
    if names is None:
        return
    import yahoo_taxonomy

    for item in names["translated"]:
        print(f"[screener] {yahoo_taxonomy.describe_translation(item)}")
    for item in names["sector_added"]:
        print(f"[screener] {yahoo_taxonomy.describe_sector_added(item)}")
    if names["unmatched"]:
        print(f"[screener] {yahoo_taxonomy.describe_unmatched(names['unmatched'])}. "
              f"They are left out of the search.")
    if portfolio_id:
        try:
            import scan_health
            scan_health.record_screener_names(portfolio_id, names)
        except Exception as exc:  # operator telemetry must never stop a screen
            print(f"[screener] could not record search names on the scan record: {exc}")


def run_screen(config: dict, portfolio_id: str = None) -> list:
    """
    Run a yfscreen query and return a deduplicated list of US-listed ticker strings.

    Sector and industry names are first translated to Yahoo's own names
    (`translate_screener_names`); names that match nothing are left out and
    recorded on the running scan's health record. Two cases return []
    (uncached) instead of screening something far wider than the desk asked
    for: every name misses (that would be the whole market), or the desk named
    industries and none of them matched (that would be the whole of its
    sectors).

    Caches results for 24 hours at:
        data/portfolios/{portfolio_id}/screener_cache.json

    Cache is skipped if portfolio_id is None.

    Args:
        config:       Screener config dict (see build_screener_filters).
        portfolio_id: Portfolio identifier used for cache path.

    Returns:
        List of ticker strings.
    """
    had_sectors = bool(config.get("sectors"))
    had_industries = bool(config.get("industries"))
    config, names = translate_screener_names(config)
    _report_screener_names(names, portfolio_id)
    # Before translation Yahoo returned nothing for these names. Dropping the
    # misses must not turn "nothing" into thousands of unrelated companies.
    if had_industries and not config.get("industries"):
        print("[screener] No industry this desk names matched Yahoo — no screen run, "
              "nothing cached (its sectors alone would bring in unrelated companies)")
        return []
    if had_sectors and not config.get("sectors") and not had_industries:
        print("[screener] No search name matched Yahoo — no screen run, nothing cached")
        return []

    # --- cache check ---
    # Cache key hashes the filter signature: any change to sectors/industries/cap
    # bounds/region produces a different hash → different file → guaranteed miss.
    # This is the fix for the bug where editing config silently served stale
    # results until the 24h TTL expired.
    cache_path = None
    key = ""
    stale_tickers = []
    stale_age_seconds = None
    if portfolio_id:
        key = cache_key(_filter_signature(config))
        cache_path = _screener_cache_path(portfolio_id, key)
        if cache_path.exists():
            try:
                with cache_path.open() as f:
                    cached = json.load(f)
                ts = datetime.fromisoformat(cached["timestamp"])
                now = datetime.now(timezone.utc)
                if ts.tzinfo is None:
                    ts = ts.replace(tzinfo=timezone.utc)
                age_seconds = (now - ts).total_seconds()
                cached_tickers = list(cached.get("tickers") or [])
                if age_seconds < TTL.UNIVERSE_DAILY:
                    tickers = cached_tickers
                    if not tickers:
                        raise ValueError("empty screener cache")
                    _screener_log.hit(key, age_seconds, count=cached.get("count", len(tickers)))
                    print(
                        f"[screener] Using cached results ({cached['count']} tickers,"
                        f" {age_seconds / 3600:.1f}h old)"
                    )
                    return tickers
                if cached_tickers:
                    stale_tickers = cached_tickers
                    stale_age_seconds = age_seconds
                _screener_log.miss(key, reason="ttl_expired", age_s=int(age_seconds))
            except Exception as e:
                _screener_log.miss(key, reason="read_error", error=str(e))
                print(f"[screener] Cache read error, re-running screen: {e}")
        else:
            _screener_log.miss(key, reason="absent")

    if uses_local_industry_filter(config):
        unique, fetch_failed, partial = _screen_with_local_industries(config)
    else:
        unique, fetch_failed, partial = _fetch_screen(config)

    # Fail open to the last non-empty result for this exact filter signature.
    # A stale full universe is safer than an empty or truncated board, and the
    # stale age is printed so the fallback can never masquerade as fresh data.
    if stale_tickers and (fetch_failed or partial or not unique):
        age_h = (stale_age_seconds or 0) / 3600
        print(
            f"[screener] Yahoo unavailable/partial — using last non-empty cache "
            f"({len(stale_tickers)} tickers, {age_h:.1f}h old)"
        )
        _screener_log.hit(key, stale_age_seconds or 0,
                          count=len(stale_tickers), stale_fallback=True)
        return stale_tickers

    # --- write cache ---
    # Never cache an empty result. A 0-ticker screen almost always means a
    # transient screener failure (rate limit / empty response), not "the market
    # has no matching stocks." Caching it would poison discovery for the full
    # TTL (24h) and silently leave the portfolio scanning an empty universe.
    # Returning [] uncached means the next scan simply retries.
    # Also never cache a PARTIAL screen (audit E5) — a mid-pagination fetch error
    # leaves a truncated but non-empty universe; caching it as complete would
    # feed a shrunken candidate menu for the full TTL.
    if partial:
        print(f"[screener] partial result ({len(unique)} tickers) — NOT caching; next scan retries")
    if cache_path is not None and unique and not partial:
        try:
            cache_path.parent.mkdir(parents=True, exist_ok=True)
            payload_str = json.dumps(
                {
                    "timestamp": datetime.now(timezone.utc).isoformat(),
                    "count": len(unique),
                    "tickers": unique,
                    "filter_signature": _filter_signature(config),
                },
                indent=2,
            )
            cache_path.write_text(payload_str)
            _screener_log.write(key, size_bytes=len(payload_str), count=len(unique))
        except Exception as e:
            print(f"[screener] Cache write error: {e}")

        # Sweep stale hash files (>7d) so the dir doesn't grow forever as
        # users iterate on filters. Cheap; runs at most once per scan.
        swept = _sweep_stale_cache_files(portfolio_id, "screener_cache")
        if swept:
            _screener_log.evict(key, reason="retention_sweep", count=swept)

    return unique


# ---------------------------------------------------------------------------
# Claude AI Refinement
# ---------------------------------------------------------------------------

def _get_api_key() -> Optional[str]:
    """Get Anthropic API key from environment.

    Cron scripts and run_dashboard.sh source .env via `set -a; source .env; set +a`
    so the env var is set by the time this runs. Don't manually parse .env here —
    that pattern breaks under any deployment that exports the var differently
    (systemd, Docker, CI, manual export)."""
    return os.environ.get("ANTHROPIC_API_KEY")


def _refinement_key(prompt_text: str, upstream_tickers: list[str]) -> str:
    """
    Hash the refinement prompt + an upstream-result fingerprint.

    Including upstream_tickers means refinement auto-invalidates whenever the
    screener feeding it produces a different ticker set. Editing the prompt
    alone OR widening/narrowing the screener ALONE both bust the cache.
    Without this, prompt edits would silently serve stale Claude output for
    up to 7 days.
    """
    upstream_hash = cache_key(sorted(upstream_tickers))
    return cache_key({"prompt": prompt_text, "upstream": upstream_hash})


def _load_refinement_cache(
    portfolio_id: str,
    key: str,
    max_age_days: int = 7,
) -> Optional[list]:
    """Load refinement cache if it exists and is within max_age_days."""
    cache_path = _refinement_cache_path(portfolio_id, key)
    if not cache_path.exists():
        _refinement_log.miss(key, reason="absent")
        return None
    try:
        with cache_path.open() as f:
            cached = json.load(f)
        ts = datetime.fromisoformat(cached["timestamp"])
        now = datetime.now(timezone.utc)
        if ts.tzinfo is None:
            ts = ts.replace(tzinfo=timezone.utc)
        age_seconds = (now - ts).total_seconds()
        if age_seconds < max_age_days * 86_400:
            _refinement_log.hit(key, age_seconds, count=cached.get("count", 0))
            print(f"[refinement] Using cached results ({cached['count']} tickers, {age_seconds / 86_400:.1f}d old)")
            return cached["tickers"]
        _refinement_log.miss(key, reason="ttl_expired", age_s=int(age_seconds))
    except Exception as e:
        _refinement_log.miss(key, reason="read_error", error=str(e))
        print(f"[refinement] Cache read error: {e}")
    return None


def _save_refinement_cache(tickers: list, portfolio_id: str, key: str) -> None:
    """Save refinement results to cache."""
    cache_path = _refinement_cache_path(portfolio_id, key)
    try:
        cache_path.parent.mkdir(parents=True, exist_ok=True)
        payload = json.dumps(
            {
                "timestamp": datetime.now(timezone.utc).isoformat(),
                "count": len(tickers),
                "tickers": tickers,
            },
            indent=2,
        )
        cache_path.write_text(payload)
        _refinement_log.write(key, size_bytes=len(payload), count=len(tickers))
    except Exception as e:
        print(f"[refinement] Cache write error: {e}")

    # Same sweep as screener — keep dir bounded.
    swept = _sweep_stale_cache_files(portfolio_id, "refinement_cache")
    if swept:
        _refinement_log.evict(key, reason="retention_sweep", count=swept)


def maybe_refine_with_claude(tickers: list, refinement_config: dict, portfolio_id: str = None) -> list:
    """
    Optionally filter a ticker list using Claude for thematic portfolio refinement.

    Args:
        tickers:           List of ticker strings from the screener.
        refinement_config: Dict with keys: enabled (bool), prompt (str).
        portfolio_id:      Portfolio identifier used for cache path.

    Returns:
        Filtered list of tickers (subset of input), or original list unchanged.
    """
    if not refinement_config.get("enabled", False):
        return tickers

    if len(tickers) < 50:
        print(f"[refinement] Skipping — only {len(tickers)} tickers (need ≥50)")
        return tickers

    prompt_text = refinement_config.get("prompt", "")
    if not prompt_text:
        return tickers

    # Check cache. Key combines prompt + upstream ticker set so that any change
    # to either invalidates the cache automatically. No more "edit refinement
    # prompt, get last week's filtered result for 7 days."
    refinement_key = ""
    if portfolio_id:
        refinement_key = _refinement_key(prompt_text, tickers)
        cached = _load_refinement_cache(portfolio_id, refinement_key)
        # Empty cache = poisoned, not "zero matches" (the empty-screener-cache
        # incident class, but with a 7-day TTL). Treat as a miss and re-call.
        if cached:
            # Validate cached tickers against current ticker set
            original_set = set(tickers)
            valid = [t for t in cached if t in original_set]
            if valid:
                return valid

    # Call Claude
    try:
        import anthropic

        api_key = _get_api_key()
        if not api_key:
            print("[refinement] Warning: ANTHROPIC_API_KEY not found — skipping refinement")
            return tickers

        client = anthropic.Anthropic(api_key=api_key, timeout=120.0)

        ticker_list_str = ", ".join(tickers)
        user_prompt = (
            f"You are filtering a stock universe for a thematic portfolio.\n\n"
            f"SCREENER RESULTS ({len(tickers)} tickers):\n"
            f"{ticker_list_str}\n\n"
            f"FILTER CRITERIA:\n"
            f"{prompt_text}\n\n"
            f"Return ONLY a JSON array of ticker symbols that match the criteria. "
            f"Include tickers that clearly fit and exclude those that don't. "
            f"Aim for 30-100 tickers.\n\n"
            f'Example: ["STRL", "ACM", "DY", "BLD"]'
        )

        message = client.messages.create(
            model=_SCREENER_MODEL,
            max_tokens=4096,
            messages=[{"role": "user", "content": user_prompt}],
        )

        response_text = message.content[0].text

        # Parse JSON array from response
        match = re.search(r"\[.*?\]", response_text, re.DOTALL)
        if not match:
            print("[refinement] Warning: could not find JSON array in Claude response — returning original")
            return tickers

        raw_filtered = json.loads(match.group(0))

        # Validate: only keep tickers that were in the original list
        original_set = set(tickers)
        filtered = [t.upper() for t in raw_filtered if isinstance(t, str) and t.upper() in original_set]

        print(f"[refinement] Claude filtered {len(tickers)} → {len(filtered)} tickers")

        # Empty result = malformed/hallucinated response (the prompt contract
        # says "aim for 30-100"), not a legitimate zero-match. Same handling as
        # the parse-failure branch: never cache it, return the originals.
        # Mirrors the screener cache's non-empty guard.
        if not filtered:
            print("[refinement] Warning: Claude returned no valid tickers — returning original")
            return tickers

        if portfolio_id and refinement_key:
            _save_refinement_cache(filtered, portfolio_id, refinement_key)

        return filtered

    except Exception as e:
        print(f"[refinement] Warning: Claude refinement failed ({e}) — returning original tickers")
        return tickers
