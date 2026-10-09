"""Phase 1-3 shadow candidate selection from supplied, point-in-time inputs.

This module does not alter the live discovery/analyze route or persist a board.
All inputs are supplied by a caller; no price, metadata, or provider fetch occurs.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass
from datetime import date, datetime, timezone
from hashlib import sha256
import json
from math import isfinite
from typing import Any, Mapping

import pandas as pd
import numpy as np

from name_screen import is_blank_check_name, word_boundary_enabled
from security_type import is_disallowed_instrument
from stock_discovery import StockDiscovery, _sector_matches
from stock_scorer import StockScorer


MEASUREMENT_VERSION = "shared-measurements-v1"
BOARD_VERSION = "shadow-candidate-board-v1"
DERIVED_FIELDS = frozenset({"last_close", "avg_volume_20d", "relative_volume", "momentum_20d", "baseline_score"})
IDENTITY_MAX_AGE_DAYS = 30
FUNDAMENTAL_MAX_AGE_DAYS = 90
NUMERIC_INFO_FIELDS = frozenset({"marketCap", "grossMargins", "revenueGrowth",
    "earningsQuarterlyGrowth", "returnOnEquity", "debtToEquity", "forwardPE", "trailingPE"})
TEXT_INFO_FIELDS = frozenset({"quoteType", "longName", "shortName", "sector",
    "industry", "longBusinessSummary", "legalType", "fundFamily", "category"})


def _utc(value: datetime | str) -> datetime:
    result = datetime.fromisoformat(value.replace("Z", "+00:00")) if isinstance(value, str) else value
    if result.tzinfo is None:
        raise ValueError("timestamps must include a timezone")
    return result.astimezone(timezone.utc)


def _iso(value: datetime | str) -> str:
    return _utc(value).isoformat()


@dataclass(frozen=True)
class Measurement:
    value: Any
    source: str
    observed_at: str | None
    available_at: str | None
    collected_at: str
    status: str = "observed"
    unit: str | None = None
    definition: str | None = None
    observed_date: str | None = None
    missing_reason: str | None = None

    def __post_init__(self):
        if self.status not in {"observed", "missing"}:
            raise ValueError("measurement status must be observed or missing")
        if not self.source:
            raise ValueError("measurement source is required")
        _utc(self.collected_at)
        if self.observed_at is not None:
            _utc(self.observed_at)
        if self.available_at is not None:
            _utc(self.available_at)
        if self.observed_date is not None:
            date.fromisoformat(self.observed_date)
        if self.observed_at and self.available_at and _utc(self.available_at) < _utc(self.observed_at):
            raise ValueError("available_at cannot precede observed_at")
        if self.observed_date and self.available_at and _utc(self.available_at).date() < date.fromisoformat(self.observed_date):
            raise ValueError("available_at cannot precede observed_date")
        if self.available_at and _utc(self.collected_at) < _utc(self.available_at):
            raise ValueError("collected_at cannot precede available_at")
        if self.status == "missing" and self.value is not None:
            raise ValueError("missing measurement cannot have a value")
        if self.status == "missing" and not self.missing_reason:
            raise ValueError("missing measurement requires missing_reason")
        if isinstance(self.value, float) and not isfinite(self.value):
            raise ValueError("measurement value must be finite")
        if not isinstance(self.value, (str, int, float, bool, type(None))):
            raise TypeError("measurement value must be a JSON scalar")

    def usable(self, as_of: datetime, max_age_days: int | None = None) -> tuple[bool, str]:
        if self.status != "observed" or self.value is None:
            return False, "missing"
        # Collection is not publication. Unknown publication time is unknown.
        if self.available_at is None:
            return False, "availability_unknown"
        if (_utc(self.available_at) > as_of or
                self.observed_at and _utc(self.observed_at) > as_of or
                self.observed_date and date.fromisoformat(self.observed_date) > as_of.date()):
            return False, "future_input"
        if _utc(self.collected_at) > as_of:
            return False, "future_collection"
        if max_age_days is not None:
            if (as_of - _utc(self.available_at)).total_seconds() > max_age_days * 86400:
                return False, "stale"
            if self.observed_at and (as_of - _utc(self.observed_at)).total_seconds() > max_age_days * 86400:
                return False, "stale_observation"
            if self.observed_date and (as_of.date() - date.fromisoformat(self.observed_date)).days > max_age_days:
                return False, "stale_observation"
        return True, "usable"


@dataclass(frozen=True)
class StrategyProfile:
    profile_id: str
    version: str
    horizon_sessions: int | None
    objective: str
    required_evidence: tuple[str, ...]
    ranking_fields: tuple[str, ...]
    evidence_definitions: tuple[tuple[str, str], ...] = ()
    capability_gaps: tuple[str, ...] = ()
    # Rank fields are direct, descending observations. No unvalidated weights.
    normalization: str = "lexicographic raw observed values, descending"
    route_quotas: tuple[int, int, int] = (20, 15, 5)
    max_evidence_age_days: int = 90


PROFILES: dict[str, StrategyProfile] = {
    "baseline-score-v1": StrategyProfile("baseline-score-v1", "1", None,
        "Reproducible legacy composite ranking; economic horizon unvalidated", (), ("baseline_score",)),
    "short-event-v1": StrategyProfile("short-event-v1", "1", 2,
        "Near-term event response with participation", ("event_surprise", "relative_volume"),
        ("event_surprise", "relative_volume"),
        (("event_surprise", "earnings EPS surprise percent: (reported minus consensus) / absolute consensus * 100"),
         ("relative_volume", "last supplied session volume / mean of up to 20 supplied sessions")),
        ("spread", "gap risk", "event clock", "two-session predictive validity"), max_evidence_age_days=5),
    "catalyst-v1": StrategyProfile("catalyst-v1", "1", None,
        "Documented catalyst and breakout", ("catalyst_date", "event_surprise", "relative_volume"),
        ("event_surprise", "relative_volume"),
        (("catalyst_date", "source-verified catalyst calendar date, YYYY-MM-DD"),
         ("event_surprise", "earnings EPS surprise percent: (reported minus consensus) / absolute consensus * 100"),
         ("relative_volume", "last supplied session volume / mean of up to 20 supplied sessions")),
        ("six-month resistance breakout", "3x 30-day volume", "float", "funding runway", "event clock"),
        max_evidence_age_days=30),
}

def _missing(source: str, at: str) -> Measurement:
    return Measurement(None, source, None, None, at, "missing", missing_reason="not_supplied")


def _number(value: Any) -> float | None:
    try:
        number = float(value)
    except (ValueError, TypeError):
        return None
    return number if isfinite(number) else None


def _bar_error(df: Any, as_of: datetime) -> str | None:
    """Validate the complete scorer input before any factor method can index it."""
    if not isinstance(df, pd.DataFrame) or df.empty:
        return "bars_missing"
    if not df.columns.is_unique:
        return "bar_columns_duplicate"
    required = {"High", "Low", "Close", "Volume"}
    if not required.issubset(df.columns):
        return "bar_columns_missing"
    if not isinstance(df.index, pd.DatetimeIndex):
        return "bar_dates_missing"
    if df.index.hasnans:
        return "bar_dates_invalid"
    if not df.index.is_monotonic_increasing or not df.index.is_unique:
        return "bar_dates_unordered_or_duplicate"
    if df.index.tz is None and any(ts.time() != datetime.min.time() for ts in df.index):
        return "bar_intraday_timezone_missing"
    last = df.index.max()
    if last.date() > as_of.date() or last.tzinfo is not None and last.to_pydatetime().astimezone(timezone.utc) > as_of:
        return "bars_future_session"
    if (as_of.date() - last.date()).days > 7:
        return "bars_stale_session"
    if len(df) < 20:
        return "bars_insufficient_history"
    if any(not pd.api.types.is_numeric_dtype(df[column]) for column in required):
        return "bar_values_nonnumeric"
    numeric = df[list(required)].apply(pd.to_numeric, errors="coerce")
    if not np.isfinite(numeric.to_numpy(dtype=float)).all():
        return "bar_values_nonfinite"
    if ((numeric["Close"] <= 0) | (numeric["High"] <= 0) | (numeric["Low"] <= 0) |
            (numeric["Volume"] < 0) | (numeric["High"] < numeric["Low"]) |
            (numeric["Close"] > numeric["High"]) | (numeric["Close"] < numeric["Low"])).any():
        return "bar_values_invalid"
    return None


def _bars_measurements(df: pd.DataFrame, available_at: str, collected_at: str, source: str) -> dict[str, Measurement]:
    last = df.index[-1]
    observed_date = last.date().isoformat()
    close = pd.to_numeric(df["Close"], errors="coerce")
    volume = pd.to_numeric(df["Volume"], errors="coerce")
    values = {
        "last_close": _number(close.iloc[-1]),
        "avg_volume_20d": _number(volume.iloc[-20:].mean()),
        "relative_volume": _number(volume.iloc[-1] / volume.iloc[-20:].mean()) if volume.iloc[-20:].mean() else None,
        "momentum_20d": _number((close.iloc[-1] / close.iloc[-20] - 1) * 100) if len(close) >= 20 and close.iloc[-20] else None,
    }
    definitions = {"last_close": ("price", "last supplied adjusted close"),
        "avg_volume_20d": ("shares/session", "mean of up to 20 supplied sessions"),
        "relative_volume": ("ratio", "last volume divided by mean of up to 20 sessions"),
        "momentum_20d": ("percent", "last close versus close 20 observations ago")}
    return {key: Measurement(value, source, None,
                              available_at if value is not None else None, collected_at,
                              "observed" if value is not None else "missing",
                              unit=definitions[key][0], definition=definitions[key][1],
                              observed_date=observed_date if value is not None else None,
                              missing_reason=None if value is not None else "insufficient_or_invalid_bars")
            for key, value in values.items()}


def _eligibility(discovery: StockDiscovery, ticker: str, df: pd.DataFrame,
                 info: dict, blocklist_snapshot: frozenset[str]) -> list[str]:
    """Structured desk restrictions and instrument integrity, without preference screens.

    The existing negative-margin and revenue-decline rules are investment
    preferences. This shadow check does not call _passes_filters because it can
    mutate the persistent security-type registry and includes those preferences.
    """
    reasons = []
    filters = discovery.discovery_config.get("filters", {})
    if df.empty or not {"Close", "Volume"}.issubset(df.columns):
        return ["bars_missing"]
    close = _number(df["Close"].iloc[-1])
    avg_price = _number(pd.to_numeric(df["Close"], errors="coerce").iloc[-20:].mean())
    volume_mean = _number(pd.to_numeric(df["Volume"], errors="coerce").iloc[-20:].mean())
    volume = int(volume_mean) if volume_mean is not None else None
    if close is None or close <= 0:
        reasons.append("price_invalid")
    else:
        if close < (filters.get("min_price") or 5.0) or close > (filters.get("max_price") if filters.get("max_price") is not None else float("inf")):
            reasons.append("price_range")
    if volume is None or volume < filters.get("min_avg_volume", 200000):
        recent_mean = _number(pd.to_numeric(df["Volume"], errors="coerce").iloc[-5:].mean())
        recent = int(recent_mean) if recent_mean is not None else None
        if filters.get("strict_min_avg_volume", False) or recent is None or recent < 2 * filters.get("min_avg_volume", 200000):
            reasons.append("share_volume")
    dollar_min = filters.get("min_avg_dollar_volume")
    if dollar_min is not None and (avg_price is None or volume is None or avg_price * volume < float(dollar_min)):
        reasons.append("dollar_volume")
    cap = _number(info.get("marketCap"))
    if not info.get("quoteType") or not (info.get("longName") or info.get("shortName")):
        reasons.append("security_identity_unverified")
    if (filters.get("require_metadata") or filters.get("min_market_cap_m") is not None or filters.get("max_market_cap_m") is not None) and not cap:
        reasons.append("metadata_required")
    if cap is not None:
        if cap < (filters.get("min_market_cap_m") or 0) * 1e6 or cap > (filters.get("max_market_cap_m") or float("inf")) * 1e6:
            reasons.append("market_cap_range")
    sectors = discovery.discovery_config.get("sector_filter")
    if sectors and not _sector_matches(info.get("sector", ""), sectors):
        reasons.append("sector_restriction")
    name = info.get("longName") or info.get("shortName") or ""
    if is_blank_check_name(name.lower(), word_boundary=word_boundary_enabled(discovery.config)):
        reasons.append("blank_check")
    allow = set((discovery.config.get("universe") or {}).get("allow_funds") or [])
    if ticker not in allow and is_disallowed_instrument(ticker, name=name, info=info,
            allowed_security_types=set(filters.get("allowed_security_types") or []),
            blocklist=blocklist_snapshot):
        reasons.append("instrument_type")
    return reasons


def build_shadow_candidate_board(
    discovery: StockDiscovery, *, inputs: Mapping[str, Mapping[str, Any]],
    benchmark_bars: pd.DataFrame, benchmark_available_at: str,
    benchmark_collected_at: str, benchmark_symbol: str, benchmark_source: str,
    blocklist_snapshot: frozenset[str] | set[str], as_of: datetime | str,
    profile_id: str | None = None, capacity: int = 40,
) -> dict:
    """Run StockDiscovery's supplied universe through the shadow candidate path.

    Each ticker input has ``bars``, ``bars_available_at``, ``bars_collected_at``,
    and optional ``fundamentals`` / ``events`` mappings of Measurement values.
    Fundamentals use the scorer's .info keys. The benchmark is mandatory, so
    the unchanged baseline scorer cannot make an implicit network request.
    The serializable receipt contains the candidate dictionaries PM code accepts,
    but this function never invokes a PM, ScoreStore, scans, or portfolio writes.
    """
    clock = _utc(as_of)
    if capacity < 0:
        raise ValueError("capacity must be nonnegative")
    if profile_id not in PROFILES:
        raise ValueError("explicit supported profile_id required for this desk")
    profile = PROFILES[profile_id]
    if not benchmark_symbol or not benchmark_source:
        raise ValueError("benchmark_symbol and benchmark_source required")
    if not isinstance(blocklist_snapshot, (set, frozenset)):
        raise TypeError("explicit blocklist_snapshot set required")
    frozen_blocklist = frozenset(str(t).strip().upper() for t in blocklist_snapshot)
    bench = Measurement("supplied", benchmark_source, None, benchmark_available_at, benchmark_collected_at)
    ok, why = bench.usable(clock, 7)
    if not ok:
        raise ValueError(f"usable prewarmed benchmark required: {why}")
    benchmark_error = _bar_error(benchmark_bars, clock)
    if benchmark_error:
        raise ValueError(f"invalid benchmark: {benchmark_error}")
    if len(benchmark_bars) < 5:
        raise ValueError("invalid benchmark: at least five bars required")
    scorer = StockScorer(config=discovery.config)
    scorer._benchmark_data = benchmark_bars
    effective_weights = {key: scorer.get_active_weights().get(key, default)
                         for key, default in StockScorer.DEFAULT_WEIGHTS.items()}
    eligibility_policy = {
        "filters": discovery.discovery_config.get("filters", {}),
        "sector_filter": discovery.discovery_config.get("sector_filter"),
        "allow_funds": (discovery.config.get("universe") or {}).get("allow_funds") or [],
        "word_boundary_name_match": word_boundary_enabled(discovery.config),
        "identity_max_age_days": IDENTITY_MAX_AGE_DAYS,
        "fundamental_max_age_days": FUNDAMENTAL_MAX_AGE_DAYS,
        "fundamental_preference_screens": "omitted_in_shadow",
        "blocklist_snapshot": sorted(frozen_blocklist),
    }
    rows: dict[str, dict] = {}
    excluded: dict[str, list[str]] = {}
    all_tickers = sorted({str(t).strip().upper() for t in discovery.scan_universe if str(t).strip()})
    normalized_inputs = {}
    for raw_ticker, value in inputs.items():
        ticker = str(raw_ticker).strip().upper()
        if ticker in normalized_inputs:
            raise ValueError(f"duplicate normalized ticker input: {ticker}")
        normalized_inputs[ticker] = value
    fingerprint_inputs = {"as_of": clock.isoformat(), "profile_id": profile.profile_id,
        "profile": asdict(profile), "capacity": capacity,
        "eligibility_policy": eligibility_policy,
        "weights": effective_weights, "scoring_config": discovery.config.get("scoring", {}),
        "scorer_lookback_days": scorer.lookback_days, "benchmark_symbol": benchmark_symbol,
        "benchmark_source": benchmark_source, "benchmark_available_at": benchmark_available_at,
        "benchmark_collected_at": benchmark_collected_at,
        "benchmark_bars": benchmark_bars.to_json(orient="split", date_format="iso", double_precision=15),
        "universe": all_tickers, "ticker_inputs": {}}
    for ticker in all_tickers:
        supplied = normalized_inputs.get(ticker)
        if supplied is None:
            excluded[ticker] = ["input_missing"]
            continue
        df = supplied.get("bars")
        fundamentals = supplied.get("fundamentals", {})
        events = supplied.get("events", {})
        collision = set(fundamentals) & set(events)
        collision |= (set(fundamentals) | set(events)) & DERIVED_FIELDS
        if collision:
            raise ValueError(f"measurement namespace collision for {ticker}: {sorted(collision)}")
        provided = {**fundamentals, **events}
        if any(not isinstance(m, Measurement) for m in provided.values()):
            raise TypeError("fundamentals and events must contain Measurement values")
        fingerprint_inputs["ticker_inputs"][ticker] = {
            "bars_source": supplied.get("bars_source"),
            "bars_available_at": supplied.get("bars_available_at"),
            "bars_collected_at": supplied.get("bars_collected_at"),
            "bars": df.to_json(orient="split", date_format="iso", double_precision=15) if isinstance(df, pd.DataFrame) else None,
            "measurements": {name: asdict(value) for name, value in sorted(provided.items())}}
        bar_error = _bar_error(df, clock)
        if bar_error:
            excluded[ticker] = [bar_error]
            continue
        bar_source = supplied.get("bars_source")
        if not bar_source:
            excluded[ticker] = ["bar_source_missing"]
            continue
        try:
            bar_at = Measurement("supplied", bar_source, None,
                supplied["bars_available_at"], supplied["bars_collected_at"], observed_date=df.index[-1].date().isoformat())
        except ValueError:
            excluded[ticker] = ["bars_timestamp_inconsistent"]
            continue
        usable, reason = bar_at.usable(clock, 7)
        if not usable:
            excluded[ticker] = [f"bars_{reason}"]
            continue
        measurements = _bars_measurements(df, supplied["bars_available_at"], supplied["bars_collected_at"], bar_source)
        for name, measurement in provided.items():
            measurements[name] = measurement
        for name in profile.required_evidence:
            measurements.setdefault(name, _missing("not_supplied", clock.isoformat()))
        info = {}
        statuses = {}
        invalid_fundamental = False
        for name, measurement in measurements.items():
            max_age = (profile.max_evidence_age_days if name in profile.required_evidence else
                       IDENTITY_MAX_AGE_DAYS if name in {"quoteType", "longName", "shortName", "marketCap", "sector"} else
                       FUNDAMENTAL_MAX_AGE_DAYS if name in fundamentals else None)
            valid, status = measurement.usable(clock, max_age)
            statuses[name] = status
            if valid and name in fundamentals:
                if ((name in NUMERIC_INFO_FIELDS and (isinstance(measurement.value, bool) or
                        not isinstance(measurement.value, (int, float)) or _number(measurement.value) is None)) or
                        (name in TEXT_INFO_FIELDS and not isinstance(measurement.value, str))):
                    invalid_fundamental = True
                    continue
                info[name] = measurement.value
        if invalid_fundamental:
            excluded[ticker] = ["fundamental_value_invalid"]
            continue
        reasons = _eligibility(discovery, ticker, df, info, frozen_blocklist)
        if reasons:
            excluded[ticker] = reasons
            continue
        # All supplied OHLCV is mandatory. The scorer receives no path to fetch.
        score = scorer.score_stock(ticker, info=info, df=df)
        if score is None:
            excluded[ticker] = ["baseline_score_unavailable"]
            continue
        values = {name: m.value for name, m in measurements.items() if statuses[name] == "usable"}
        values["baseline_score"] = score.composite_score
        absent = [name for name in profile.required_evidence if name not in values]
        # Do not compare opaque vendor surprise numbers on an arbitrary scale.
        surprise = measurements.get("event_surprise")
        if "event_surprise" in profile.required_evidence and surprise and (
            surprise.unit != "percent" or surprise.definition != dict(profile.evidence_definitions)["event_surprise"]
        ):
            absent.append("event_surprise_definition")
        catalyst = values.get("catalyst_date")
        if "catalyst_date" in profile.required_evidence and catalyst is not None:
            try:
                datetime.strptime(str(catalyst), "%Y-%m-%d")
            except ValueError:
                absent.append("catalyst_date_format")
        numeric = all(_number(values.get(name)) is not None for name in profile.ranking_fields)
        profile_ready = not absent and numeric
        rows[ticker] = {
            "ticker": ticker, "composite_score": score.composite_score,
            "current_price": score.current_price,
            "factor_scores": {
                "price_momentum": score.price_momentum_score,
                "earnings_growth": score.earnings_growth_score,
                "quality": score.quality_score, "volume": score.volume_score,
                "volatility": score.volatility_score, "value_timing": score.value_timing_score,
            },
            "data_completeness": score.data_completeness,
            "profile_id": profile.profile_id, "profile_version": profile.version,
            "profile_ready": profile_ready, "profile_missing": absent,
            "mandate_fit_status": "partial_evidence_only" if profile_ready else "required_evidence_missing",
            "profile_rank_values": {field: values.get(field) for field in profile.ranking_fields if field in values},
            "measurement_version": MEASUREMENT_VERSION,
            "bar_window": {"source": bar_source, "first_session": df.index[0].date().isoformat(),
                "last_session": df.index[-1].date().isoformat(), "bar_count": len(df),
                "available_at": supplied["bars_available_at"], "collected_at": supplied["bars_collected_at"]},
            "measurements": {name: asdict(item) | {"as_of_status": statuses[name]} for name, item in sorted(measurements.items())},
            "evidence_coverage": {"observed": sum(s == "usable" for s in statuses.values()), "total": len(statuses)},
        }
    baseline = sorted(rows, key=lambda t: (-rows[t]["composite_score"], t))
    evidence = sorted((t for t in rows if rows[t]["profile_ready"]),
        key=lambda t: (tuple(-float(rows[t]["profile_rank_values"][f]) for f in profile.ranking_fields), t))
    # Research route is a deterministic coverage audit: lowest covered names
    # first, then symbol. It creates capacity for names the leaders may miss.
    research = sorted(rows, key=lambda t: (rows[t]["evidence_coverage"]["observed"], t))
    routes = {"baseline_leaders": baseline, "mandate_evidence": evidence, "research": research}
    quotas = dict(zip(routes, profile.route_quotas))
    selected: dict[str, dict] = {}
    route_receipt = {}
    for route, ranking in routes.items():
        accepted = ranking[:min(quotas[route], capacity)]
        route_receipt[route] = {"quota": quotas[route], "eligible": len(ranking),
            "nominated": len(accepted), "eligible_shortfall": max(0, quotas[route] - len(ranking)),
            "capacity_shortfall": max(0, min(quotas[route], len(ranking)) - len(accepted))}
        for rank, ticker in enumerate(accepted, 1):
            entry = selected.setdefault(ticker, {**rows[ticker], "routes": []})
            entry["routes"].append({"route": route, "rank": rank,
                "reason": {"baseline_leaders": "legacy composite rank", "mandate_evidence": "complete required mandate evidence", "research": "bounded evidence coverage audit"}[route]})
    # Round-robin distinct admissions stop the baseline route from consuming a
    # small board before mandate and research names can enter. Memberships above
    # were assembled first, so overlap retains every route and rank.
    order = []
    admitted = set()
    route_lists = [routes[name][:min(quotas[name], capacity)] for name in routes]
    for rank in range(max(quotas.values(), default=0)):
        for listing in route_lists:
            if rank < len(listing) and listing[rank] not in admitted:
                admitted.add(listing[rank])
                order.append(listing[rank])
                if len(order) >= capacity:
                    break
        if len(order) >= capacity:
            break
    board = [selected[ticker] for ticker in order]
    for route in routes:
        route_receipt[route]["admitted"] = sum(
            any(member["route"] == route for member in candidate["routes"]) for candidate in board)
    admitted = {item["ticker"] for item in board}
    for ticker in rows:
        if ticker not in admitted:
            excluded[ticker] = ["route_quota_or_board_capacity"]
    receipt = {"board_version": BOARD_VERSION, "as_of": clock.isoformat(),
        "baseline_id": StockScorer.BASELINE_ID, "baseline_weights": effective_weights,
        "baseline_scoring_config": discovery.config.get("scoring", {}),
        "benchmark": {"symbol": benchmark_symbol,
            "source": benchmark_source, "available_at": benchmark_available_at,
            "collected_at": benchmark_collected_at,
            "first_session": benchmark_bars.index[0].date().isoformat(),
            "last_session": benchmark_bars.index[-1].date().isoformat(),
            "bar_count": len(benchmark_bars)},
        "profile": asdict(profile), "universe_count": len(all_tickers),
        "eligibility_policy": eligibility_policy,
        "missing_evidence_policy": "unavailable, future, or stale required observations never enter mandate ranking; baseline uses only usable supplied fundamentals",
        "ranking_ties": "ticker ascending after equal baseline or mandate rank values",
        "input_fingerprint_sha256": sha256(json.dumps(fingerprint_inputs, sort_keys=True, allow_nan=False).encode()).hexdigest(),
        "routes": route_receipt, "candidates": board, "exclusions": excluded,
        "profile_unready_count": sum(not row["profile_ready"] for row in rows.values())}
    # A shadow receipt is a portable snapshot. Never silently stringify an
    # unsupported provider object or serialize NaN as a nonstandard JSON token.
    return json.loads(json.dumps(receipt, allow_nan=False))
