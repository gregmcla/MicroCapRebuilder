"""The legacy `.info` prewarm cap must bound NETWORK fetches, not scoring input.

Live evidence, 2026-12-18: on every desk that has not opted into
`deterministic_resolution`/`hydrate_all` (aifrontier, durablevalue,
agenteconomy, sprint-15) a third of the scored board carried
quality == earnings == 50 although every one of those tickers had a fresh,
full record in the shared cache. The set of neutral tickers flipped from day to
day (348 of 468 durablevalue names flipped across 9 sessions) — the signature of
`_prewarm_info_cache`'s unseeded `shuffled[:500]`: a fresh-cached name past the
cap never reached `_info_cache`, so `_score_one` called `score_stock(info=None)`.

Missing data (a genuinely None field) stays neutral; that policy is untouched.
"""
import sys
import time
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).parent.parent))

import metadata_cache
import stock_discovery as sdm
from stock_scorer import StockScorer

FULL_INFO = {
    "sector": "Technology", "marketCap": 5_000_000_000,
    "grossMargins": 0.55, "returnOnEquity": 0.30, "debtToEquity": 20.0,
    "earningsQuarterlyGrowth": 0.40, "revenueGrowth": 0.30,
    "trailingPE": 30.0, "forwardPE": 20.0,
}
DAY = 86400.0


def _desk(config=None):
    with patch.object(sdm.StockDiscovery, "__init__", lambda self, **kw: None):
        sd = sdm.StockDiscovery()
    sd.config = config or {}
    sd.discovery_config = sd.config.get("discovery", {})
    sd._info_cache = {}
    sd._unresolved_info_set = set()
    sd._degraded_info = {}
    return sd


def _seed(records):
    metadata_cache.save_info_cache(records)
    sdm.StockDiscovery._disk_cache_loaded = False


def test_fresh_cached_names_past_the_cap_still_reach_the_scorer(monkeypatch):
    monkeypatch.delenv(metadata_cache.HYDRATE_ALL_ENV, raising=False)
    now = time.time()
    tickers = [f"T{i:04d}" for i in range(650)]  # 150 more than the 500 cap
    _seed({t: (dict(FULL_INFO), now - 5 * DAY) for t in tickers})

    sd = _desk()
    fetched = []
    with patch.object(sdm, "company_info", lambda t: fetched.append(t) or {}), \
         patch.object(sd, "_save_disk_info_cache"):
        sd._prewarm_info_cache(tickers)

    assert fetched == [], "fresh records must be served from disk, not refetched"
    missing = [t for t in tickers if not sd._info_cache.get(t)]
    assert missing == [], f"{len(missing)} fresh-cached names reached the scorer with no info"


def test_a_name_with_full_fresh_fundamentals_does_not_score_neutral(monkeypatch):
    """End to end through the real scorer, for a name PAST the cap."""
    monkeypatch.delenv(metadata_cache.HYDRATE_ALL_ENV, raising=False)
    now = time.time()
    tickers = [f"T{i:04d}" for i in range(650)]
    _seed({t: (dict(FULL_INFO), now - 5 * DAY) for t in tickers})
    sd = _desk()
    with patch.object(sdm, "company_info", lambda t: {}), \
         patch.object(sd, "_save_disk_info_cache"):
        sd._prewarm_info_cache(tickers)

    scorer = StockScorer.__new__(StockScorer)
    for t in tickers:
        q, q_real = scorer.score_quality(sd._info_cache.get(t))
        e, e_real = scorer.score_earnings_growth(sd._info_cache.get(t))
        assert (q_real, e_real) == (True, True), t
        assert (q, e) != (50.0, 50.0), t


def test_stale_and_absent_records_keep_the_capped_network_path(monkeypatch):
    """Only the FETCH budget is capped; a stale record's fundamentals are never served."""
    monkeypatch.delenv(metadata_cache.HYDRATE_ALL_ENV, raising=False)
    now = time.time()
    _seed({
        "FRESH": (dict(FULL_INFO), now - 5 * DAY),
        "STALE": (dict(FULL_INFO), now - 40 * DAY),
    })
    sd = _desk()
    fetched = []

    def fake_company_info(t):
        fetched.append(t)
        return {"sector": "Energy", "marketCap": 1}

    with patch.object(sdm, "company_info", fake_company_info), \
         patch.object(sd, "_save_disk_info_cache"):
        sd._prewarm_info_cache(["FRESH", "STALE", "ABSENT"])

    assert sorted(fetched) == ["ABSENT", "STALE"]
    assert sd._info_cache["FRESH"]["marketCap"] == FULL_INFO["marketCap"]
    assert sd._info_cache["STALE"]["sector"] == "Energy"  # refetched, not the stale record


def test_genuinely_missing_fields_still_score_neutral(monkeypatch):
    """Imputation of real gaps is unchanged: a record with no usable factor fields stays 50."""
    monkeypatch.delenv(metadata_cache.HYDRATE_ALL_ENV, raising=False)
    sparse = {"sector": "Financials", "marketCap": 2_000_000_000}
    _seed({"SPARSE": (sparse, time.time() - DAY)})
    sd = _desk()
    with patch.object(sdm, "company_info", lambda t: {}), \
         patch.object(sd, "_save_disk_info_cache"):
        sd._prewarm_info_cache(["SPARSE"])
    scorer = StockScorer.__new__(StockScorer)
    assert scorer.score_quality(sd._info_cache["SPARSE"]) == (50.0, False)
    assert scorer.score_earnings_growth(sd._info_cache["SPARSE"]) == (50.0, False)


def test_the_network_fetch_budget_is_still_capped_at_500(monkeypatch):
    """The cap's purpose survives: absent names are fetched, but never more than 500."""
    monkeypatch.delenv(metadata_cache.HYDRATE_ALL_ENV, raising=False)
    tickers = [f"A{i:04d}" for i in range(650)]  # none cached
    _seed({"UNRELATED": (dict(FULL_INFO), time.time())})
    sd = _desk()
    fetched = []
    with patch.object(sdm, "company_info", lambda t: fetched.append(t) or {}), \
         patch.object(sd, "_save_disk_info_cache"):
        sd._prewarm_info_cache(tickers)
    assert len(fetched) == 500
