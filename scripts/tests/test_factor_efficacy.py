#!/usr/bin/env python3
"""Factor efficacy — IC math, verdicts, merge-forward, fail-open.

Hermetic: no network, no live data/ reads. The verdict logic is the part that
can suspend a live gate, so it is tested directly rather than through a scan.
"""
import sys
import json
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import factor_efficacy as fe


def test_max2_uses_its_configured_one_and_two_session_horizons(tmp_path, monkeypatch):
    import data_files
    monkeypatch.setattr(data_files, "PORTFOLIOS_DIR", tmp_path / "portfolios")
    config = tmp_path / "portfolios/max2/config.json"
    config.parent.mkdir(parents=True)
    config.write_text(json.dumps({"starting_capital": 50_000.0, "factor_efficacy": {"horizons": [1, 2]}}))
    assert fe.configured_horizons("max2") == (1, 2)


# ── classify: the rule that can disarm a live gate ────────────────────────────

def test_classify_flags_inversion_only_with_evidence():
    # Negative IC *and* the top decile genuinely below the bottom decile.
    assert fe.classify(-0.06, 500, top_alpha=-5.0, bottom_alpha=-1.0) == "INVERTED"


def test_classify_requires_decile_confirmation():
    # Negative IC but the deciles disagree -> not enough to suspend a gate.
    assert fe.classify(-0.06, 500, top_alpha=1.0, bottom_alpha=-1.0) == "NEUTRAL"


def test_classify_unknown_below_min_observations():
    assert fe.classify(-0.50, 10, top_alpha=-9.0, bottom_alpha=0.0) == "UNKNOWN"


def test_classify_predictive():
    assert fe.classify(0.20, 500, top_alpha=2.0, bottom_alpha=-4.0) == "PREDICTIVE"


def test_classify_none_ic_is_unknown():
    assert fe.classify(None, 500, top_alpha=None, bottom_alpha=None) == "UNKNOWN"


def test_classify_mild_negative_is_neutral_not_inverted():
    # Just inside the band: must not disarm a gate on noise.
    assert fe.classify(-0.01, 500, top_alpha=-2.0, bottom_alpha=-1.0) == "NEUTRAL"


# ── inverted_factors: what the gate layer consumes ────────────────────────────

def test_inverted_factors_extracts_score_keys():
    report = {"factors": {
        "momentum": {"verdict": "INVERTED"},
        "value_timing": {"verdict": "PREDICTIVE"},
        "volume": {"verdict": "UNKNOWN"},
    }}
    assert fe.inverted_factors(report) == {"momentum"}


def test_inverted_factors_none_report_is_empty():
    assert fe.inverted_factors(None) == set()
    assert fe.inverted_factors({}) == set()


def test_inverted_factors_tolerates_garbage():
    assert fe.inverted_factors({"factors": "nonsense"}) == set()
    assert fe.inverted_factors({"factors": {"momentum": "nope"}}) == set()


# ── prompt block ──────────────────────────────────────────────────────────────

def test_format_block_empty_when_no_report():
    assert fe.format_efficacy_block(None) == ""
    assert fe.format_efficacy_block({"factors": {}}) == ""


def test_format_block_empty_when_everything_unknown():
    report = {"n_observations": 5, "factors": {"momentum": {"verdict": "UNKNOWN", "ic_mean": None, "n": 5}}}
    assert fe.format_efficacy_block(report) == ""


def test_format_block_names_the_inverted_factor():
    report = {"n_observations": 900, "lookback_days": 45, "benchmark": "SPY",
              "factors": {
                  "momentum": {"ic_mean": -0.08, "n": 900, "verdict": "INVERTED",
                               "top_decile_alpha": -5.5, "bottom_decile_alpha": -2.1},
                  "value_timing": {"ic_mean": 0.19, "n": 900, "verdict": "PREDICTIVE",
                                   "top_decile_alpha": 2.2, "bottom_decile_alpha": -4.6},
              }}
    block = fe.format_efficacy_block(report)
    assert "momentum" in block and "INVERTED" in block
    assert "value_timing" in block and "PREDICTIVE" in block
    assert "FACTOR EFFICACY" in block


# ── merge-forward: coverage must never silently regress ───────────────────────

def test_merge_forward_keeps_prior_when_new_is_blank():
    prior = {"portfolio_id": "x", "n_observations": 800,
             "factors": {"momentum": {"verdict": "INVERTED", "ic_mean": -0.08, "n": 800}}}
    fresh = {"portfolio_id": "x", "n_observations": 0, "factors": {}}
    merged = fe.merge_forward(prior, fresh)
    assert merged["factors"]["momentum"]["verdict"] == "INVERTED"
    assert merged.get("stale") is True


def test_merge_forward_prefers_fresh_when_it_has_data():
    prior = {"n_observations": 800, "factors": {"momentum": {"verdict": "INVERTED", "n": 800}}}
    fresh = {"n_observations": 900, "factors": {"momentum": {"verdict": "PREDICTIVE", "n": 900}}}
    merged = fe.merge_forward(prior, fresh)
    assert merged["factors"]["momentum"]["verdict"] == "PREDICTIVE"
    assert not merged.get("stale")


def test_merge_forward_carries_factor_absent_from_fresh():
    prior = {"n_observations": 800, "factors": {"momentum": {"verdict": "INVERTED", "n": 800},
                                                "quality": {"verdict": "PREDICTIVE", "n": 800}}}
    fresh = {"n_observations": 900, "factors": {"momentum": {"verdict": "NEUTRAL", "n": 900}}}
    merged = fe.merge_forward(prior, fresh)
    assert merged["factors"]["momentum"]["verdict"] == "NEUTRAL"
    assert merged["factors"]["quality"]["verdict"] == "PREDICTIVE"


def test_merge_forward_with_no_prior_returns_fresh():
    fresh = {"n_observations": 900, "factors": {"momentum": {"verdict": "NEUTRAL"}}}
    assert fe.merge_forward(None, fresh) == fresh


# ── io ────────────────────────────────────────────────────────────────────────

def test_load_efficacy_missing_file_returns_none(tmp_path, monkeypatch):
    monkeypatch.setenv("MCR_DATA_DIR", str(tmp_path))
    assert fe.load_efficacy("nonexistent-desk") is None


def test_load_efficacy_unreadable_file_returns_none(tmp_path, monkeypatch):
    monkeypatch.setenv("MCR_DATA_DIR", str(tmp_path))
    d = tmp_path / "portfolios" / "brokendesk"
    d.mkdir(parents=True)
    (d / "factor_efficacy.json").write_text("{not json")
    assert fe.load_efficacy("brokendesk") is None


# ── pearson ───────────────────────────────────────────────────────────────────

def test_ic_is_none_for_constant_factor():
    assert fe.pearson([50.0, 50.0, 50.0, 50.0], [1.0, -2.0, 3.0, -4.0]) is None


def test_pearson_matches_known_value():
    assert fe.pearson([1, 2, 3, 4], [2, 4, 6, 8]) == pytest.approx(1.0)
    assert fe.pearson([1, 2, 3, 4], [8, 6, 4, 2]) == pytest.approx(-1.0)


def test_pearson_too_few_points_is_none():
    assert fe.pearson([1, 2], [3, 4]) is None


# ── the gate-key alias, the one naming mismatch in the system ─────────────────

def test_gate_alias_maps_price_momentum_to_momentum():
    assert fe.GATE_FACTOR_ALIASES["price_momentum"] == "momentum"


# ── stale reports keep their true measurement time ────────────────────────────

def test_stale_carry_keeps_the_time_it_was_measured():
    prior = {"generated_at": "2026-09-08T13:34:57", "n_observations": 800,
             "factors": {"momentum": {"verdict": "INVERTED", "ic_mean": -0.08, "n": 800}}}
    fresh = {"generated_at": "2026-12-21T17:40:00", "n_observations": 0, "factors": {}}
    merged = fe.merge_forward(prior, fresh)
    assert merged["stale"] is True
    assert merged["generated_at"] == "2026-09-08T13:34:57"
    assert merged["last_attempt_at"] == "2026-12-21T17:40:00"
    assert "measured 2026-09-08" in fe.format_efficacy_block(merged)


# ── nightly refresh: bounded, isolated, never destructive ─────────────────────

@pytest.fixture
def desks(tmp_path, monkeypatch):
    """Throwaway data dir with a daily_scores.jsonl for desks a, b, c (not d)."""
    monkeypatch.setenv("MCR_DATA_DIR", str(tmp_path))
    row = json.dumps({"date": __import__("datetime").date.today().isoformat(),
                      "ticker": "AAA", "momentum": 50})
    for pid in ("a", "b", "c"):
        d = tmp_path / "portfolios" / pid
        d.mkdir(parents=True)
        (d / "daily_scores.jsonl").write_text(row + "\n")
    (tmp_path / "portfolios" / "d").mkdir()
    return tmp_path


def test_refresh_all_isolates_a_failing_desk(desks):
    seen = []

    def compute(pid):
        seen.append(pid)
        if pid == "b":
            raise RuntimeError("provider down")
        return {"portfolio_id": pid}

    out = fe.refresh_all(["a", "b", "c", "d"], compute=compute, per_desk_seconds=None)
    assert seen == ["a", "b", "c"]
    assert out["refreshed"] == ["a", "c"]
    assert list(out["failed"]) == ["b"] and "provider down" in out["failed"]["b"]
    assert out["no_scores"] == ["d"]   # nothing to measure: no empty report written


def test_refresh_all_reports_stale_and_writes_nothing_itself(desks):
    out = fe.refresh_all(["a"], per_desk_seconds=None,
                         compute=lambda pid: {"stale": True})
    assert out["stale"] == ["a"] and out["refreshed"] == []
    assert not (desks / "portfolios" / "a" / "factor_efficacy.json").exists()


def test_refresh_all_stops_starting_desks_after_the_deadline(desks):
    ticks = iter([0.0, 0.0, 100.0, 100.0, 100.0])
    seen = []
    out = fe.refresh_all(["a", "b", "c"], deadline_seconds=50, per_desk_seconds=None,
                         compute=lambda pid: seen.append(pid) or {}, clock=lambda: next(ticks))
    assert seen == ["a"]
    assert out["not_reached"] == ["b", "c"]


def test_refresh_all_abandons_a_hung_desk_and_goes_on(desks):
    import time

    def compute(pid):
        if pid == "a":
            time.sleep(5)
        return {}

    t0 = time.monotonic()
    out = fe.refresh_all(["a", "b"], compute=compute, per_desk_seconds=0.2)
    assert time.monotonic() - t0 < 3
    assert "a" in out["failed"] and "exceeded" in out["failed"]["a"]
    assert out["refreshed"] == ["b"]


def test_a_failed_recompute_never_overwrites_a_good_report(desks, monkeypatch):
    """End to end through compute_efficacy: no bars -> prior kept, marked stale."""
    path = desks / "portfolios" / "a" / "factor_efficacy.json"
    good = {"portfolio_id": "a", "generated_at": "2026-09-08T13:34:57", "n_observations": 800,
            "factors": {"momentum": {"verdict": "INVERTED", "ic_mean": -0.08, "n": 800}}}
    path.write_text(json.dumps(good))
    monkeypatch.setattr(fe, "_close_series", lambda t: None)
    monkeypatch.setattr(fe, "_batch_close_series", lambda tickers, **k: {})
    out = fe.refresh_all(["a"], per_desk_seconds=None)
    saved = json.loads(path.read_text())
    assert out["stale"] == ["a"]
    assert saved["factors"]["momentum"]["verdict"] == "INVERTED"
    assert saved["stale"] is True and saved["generated_at"] == good["generated_at"]


def test_cli_exits_zero_even_when_every_desk_fails(desks, monkeypatch, capsys):
    monkeypatch.setattr(fe, "compute_efficacy", lambda pid, **k: (_ for _ in ()).throw(OSError("disk")))
    monkeypatch.setattr("portfolio_registry.list_portfolios",
                        lambda active_only=True: [type("P", (), {"id": i})() for i in ("a", "b")])
    assert fe.main(["--refresh-all", "--per-desk", "0"]) == 0
    out = capsys.readouterr().out
    assert "2 failed" in out and "OSError" in out
