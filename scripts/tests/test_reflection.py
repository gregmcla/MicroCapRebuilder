import json
import multiprocessing
import os
from pathlib import Path
from unittest.mock import MagicMock, patch
import pytest
from reflection import (
    read_observations,
    write_observations,
    read_shared_observations,
    write_shared_observations,
    format_observations_block,
    build_reflection_prompt,
    parse_reflection_response,
    apply_curation_operations,
    ledger_stats,
    run_reflection,
    commit_shared_operations,
    commit_portfolio_operations,
    MAX_OBSERVATIONS_PER_PORTFOLIO,
    MIN_SAMPLE_FOR_NEW,
)


def _shared_writer_process(root: str, portfolio_id: str, claim: str) -> None:
    os.environ["MCR_DATA_DIR"] = root
    commit_shared_operations([{
        "regime": "ALL", "claim": claim, "sample_size": 99,
        "win_rate": .99, "evidence_tickers": [portfolio_id.upper()],
    }], portfolio_id, "2026-05-27T12:00:00Z")


def _portfolio_writer_process(root: str, ticker: str, claim: str) -> None:
    os.environ["MCR_DATA_DIR"] = root
    commit_portfolio_operations("p1", {
        "retire": [],
        "update": [],
        "add": [{
            "regime": "ALL",
            "claim": claim,
            "sample_size": 99,
            "win_rate": .99,
            "evidence_tickers": [ticker],
        }],
        "add_shared": [],
    }, "2026-05-27T12:00:00Z")


def _seed(tmp_path, portfolio_id, observations):
    pdir = tmp_path / "portfolios" / portfolio_id
    pdir.mkdir(parents=True)
    (pdir / "observations.json").write_text(json.dumps({
        "updated": "2026-05-20T00:00:00Z", "cycle_count": 0, "observations": observations
    }))


def _seed_ledger(tmp_path, portfolio_id, rows):
    """rows: list of (ticker, close_date, pnl, pnl_pct)."""
    pdir = tmp_path / "portfolios" / portfolio_id
    pdir.mkdir(parents=True, exist_ok=True)
    lines = ["ticker,close_date,pnl,pnl_pct"]
    lines += [f"{t},{d},{pnl},{pct}" for t, d, pnl, pct in rows]
    (pdir / "post_mortems.csv").write_text("\n".join(lines) + "\n")


def test_read_observations_returns_empty_when_no_file(tmp_path, monkeypatch):
    monkeypatch.setenv("MCR_DATA_DIR", str(tmp_path))
    (tmp_path / "portfolios" / "p1").mkdir(parents=True)
    assert read_observations("p1") == []


def test_promoted_label_alone_cannot_reach_prompt_before_ledger_binding(tmp_path, monkeypatch):
    monkeypatch.setenv("MCR_DATA_DIR", str(tmp_path))
    obs = [
        {"id": "o1", "state": "PROMOTED", "stats_source": "ledger", "regime": "BULL",     "claim": "BULL only claim", "sample_size": 12, "win_rate": 0.6, "last_updated": "2026-05-27T00:00:00Z"},
        {"id": "o2", "state": "PROMOTED", "stats_source": "ledger", "regime": "BEAR",     "claim": "BEAR only claim", "sample_size": 8,  "win_rate": 0.3, "last_updated": "2026-05-27T00:00:00Z"},
        {"id": "o3", "state": "PROMOTED", "stats_source": "ledger", "regime": "ALL",      "claim": "Universal claim", "sample_size": 30, "win_rate": 0.5, "last_updated": "2026-05-27T00:00:00Z"},
        {"id": "o4", "state": "PROMOTED", "stats_source": "ledger", "regime": "SIDEWAYS", "claim": "Sideways claim",  "sample_size": 5,  "win_rate": 0.4, "last_updated": "2026-05-27T00:00:00Z"},
    ]
    text = format_observations_block(obs, regime="BULL")
    assert text == ""


def test_format_observations_block_empty():
    assert format_observations_block([], regime="BULL") == ""


def test_legacy_quarantined_and_shadow_observations_never_reach_prompt():
    observations = [
        {"id": "legacy", "regime": "BULL", "claim": "legacy claim", "sample_size": 99, "win_rate": .99},
        {"id": "shadow", "state": "SHADOW", "regime": "BULL", "claim": "shadow claim", "sample_size": 99, "win_rate": .99},
        {"id": "forged-live", "state": "PROMOTED", "stats_source": "ledger", "regime": "BULL", "claim": "forged promoted claim", "sample_size": 30, "win_rate": .6},
    ]
    text = format_observations_block(observations, regime="BULL")
    assert "forged promoted claim" not in text
    assert "legacy claim" not in text
    assert "shadow claim" not in text


def test_shared_observation_requires_promoted_same_dna_by_default():
    shared = [
        {"id": "same", "state": "PROMOTED", "stats_source": "ledger", "source_portfolio_id": "a", "source_dna_id": "dna-a", "regime": "ALL", "claim": "same dna", "sample_size": 30, "win_rate": .6},
        {"id": "other", "state": "PROMOTED", "stats_source": "ledger", "source_portfolio_id": "b", "source_dna_id": "dna-b", "regime": "ALL", "claim": "other dna", "sample_size": 30, "win_rate": .6},
        {"id": "shadow", "state": "SHADOW", "source_portfolio_id": "a", "source_dna_id": "dna-a", "regime": "ALL", "claim": "shadow same dna", "sample_size": 30, "win_rate": .6},
    ]
    text = format_observations_block([], "BULL", shared, target_dna_id="dna-a")
    assert "same dna" not in text
    assert "other dna" not in text
    assert "shadow same dna" not in text


def test_reflection_cannot_rewrite_a_promoted_observation():
    original = {
        "id": "live", "state": "PROMOTED", "regime": "BULL",
        "claim": "approved wording", "sample_size": 30, "win_rate": .6,
        "stats_source": "ledger",
    }
    result = apply_curation_operations([original], {
        "retire": [],
        "update": [{"id": "live", "claim": "model rewrite", "sample_size": 40, "win_rate": .7}],
        "add": [],
    }, now="2026-05-27T12:00:00Z")

    live = next(o for o in result if o["id"] == "live")
    revision = next(o for o in result if o.get("supersedes") == "live")
    assert live["claim"] == "approved wording"
    assert live["state"] == "PROMOTED"
    assert revision["claim"] == "model rewrite"
    assert revision["state"] == "SHADOW"
    assert revision["artifact_type"] == "observation"
    assert isinstance(revision["artifact_type"], str)


def test_build_reflection_prompt_includes_inputs():
    prompt = build_reflection_prompt(
        portfolio_id="p1",
        regime="BULL",
        portfolio_observations=[{"id": "o1", "regime": "BULL", "claim": "A claim", "sample_size": 10, "win_rate": 0.5}],
        shared_observations=[{"id": "s1", "regime": "ALL", "claim": "Shared claim", "sample_size": 50, "win_rate": 0.55, "portfolios": ["max"]}],
        clustered_history="CLUSTERED HISTORY HERE",
        per_trade_history="DETAILED TRADES HERE",
    )
    assert "p1" in prompt
    assert "BULL" in prompt
    assert "A claim" in prompt
    assert "Shared claim" in prompt
    assert "CLUSTERED HISTORY HERE" in prompt
    assert "DETAILED TRADES HERE" in prompt
    assert "retire" in prompt.lower()
    assert "update" in prompt.lower()
    assert "add" in prompt.lower()
    assert "json" in prompt.lower()


def test_reflection_prompt_caps_append_only_history_without_hiding_promoted():
    records = [
        {
            "id": f"shadow-{index}",
            "state": "SHADOW",
            "regime": "ALL",
            "claim": f"shadow claim {index}",
            "last_updated": f"2026-05-{index + 1:02d}T00:00:00Z",
        }
        for index in range(MAX_OBSERVATIONS_PER_PORTFOLIO + 5)
    ]
    records.append({
        "id": "promoted-old",
        "state": "PROMOTED",
        "regime": "ALL",
        "claim": "promoted must remain reviewable",
        "last_updated": "2020-01-01T00:00:00Z",
    })
    prompt = build_reflection_prompt(
        "p1", "BULL", records, [], "cluster", "trades",
    )
    assert "promoted must remain reviewable" in prompt
    assert "shadow claim 29" in prompt
    assert ":: shadow claim 0" not in prompt


def test_parse_reflection_response_extracts_operations():
    response = '''Here is my curation:
```json
{
  "retire": ["obs-2026-05-01-003"],
  "update": [
    {"id": "obs-2026-05-15-002", "claim": "Updated claim", "sample_size": 18, "win_rate": 0.61, "evidence_tickers": ["A","B"]}
  ],
  "add": [
    {"regime": "BULL", "claim": "New BULL observation", "sample_size": 7, "win_rate": 0.71, "evidence_tickers": ["X","Y"]}
  ],
  "add_shared": [
    {"regime": "ALL", "claim": "New shared observation", "sample_size": 12, "win_rate": 0.42, "evidence_tickers": ["P"]}
  ]
}
```
'''
    ops = parse_reflection_response(response)
    assert ops["retire"] == ["obs-2026-05-01-003"]
    assert len(ops["update"]) == 1
    assert ops["update"][0]["id"] == "obs-2026-05-15-002"
    assert len(ops["add"]) == 1
    assert ops["add"][0]["regime"] == "BULL"
    assert len(ops["add_shared"]) == 1


def test_parse_reflection_response_handles_raw_json():
    raw = '{"retire": [], "update": [], "add": [], "add_shared": []}'
    ops = parse_reflection_response(raw)
    assert ops == {"retire": [], "update": [], "add": [], "add_shared": []}


def test_parse_reflection_response_handles_garbage():
    ops = parse_reflection_response("not json at all")
    assert ops == {"retire": [], "update": [], "add": [], "add_shared": []}


def test_apply_curation_operations_retires_updates_adds():
    existing = [
        {"id": "o1", "regime": "BULL", "claim": "old1", "sample_size": 5, "win_rate": 0.4, "first_seen": "2026-01-01T00:00:00Z", "last_updated": "2026-01-01T00:00:00Z"},
        {"id": "o2", "regime": "BULL", "claim": "old2", "sample_size": 8, "win_rate": 0.5, "first_seen": "2026-02-01T00:00:00Z", "last_updated": "2026-02-01T00:00:00Z"},
    ]
    ops = {
        "retire": ["o1"],
        "update": [{"id": "o2", "claim": "refreshed", "sample_size": 12, "win_rate": 0.66, "evidence_tickers": ["A"]}],
        "add": [{"regime": "BULL", "claim": "brand new", "sample_size": 4, "win_rate": 0.75, "evidence_tickers": ["B"]}],
    }
    result = apply_curation_operations(existing, ops, now="2026-05-27T12:00:00Z")
    ids = {o["id"] for o in result}
    assert "o1" in ids                              # retained for audit
    retired = next(o for o in result if o["id"] == "o1")
    assert retired["retirement_proposed_by"] == "reflection"
    original = next(o for o in result if o["id"] == "o2")
    refreshed = next(o for o in result if o.get("supersedes") == "o2")
    assert original["claim"] == "old2"
    assert refreshed["claim"] == "refreshed"         # updated
    assert refreshed["sample_size"] == 12
    assert refreshed["last_updated"] == "2026-05-27T12:00:00Z"
    assert original["first_seen"] == "2026-02-01T00:00:00Z"   # audit preserved
    assert refreshed["first_seen"] == "2026-05-27T12:00:00Z"  # revision born now
    assert any(o["claim"] == "brand new" for o in result)     # added
    new_obs = next(o for o in result if o["claim"] == "brand new")
    assert new_obs["first_seen"] == "2026-05-27T12:00:00Z"
    assert new_obs["id"].startswith("obs-")


def test_apply_curation_operations_rejects_low_sample_adds():
    existing = []
    ops = {"retire": [], "update": [], "add": [
        {"regime": "BULL", "claim": "too small", "sample_size": MIN_SAMPLE_FOR_NEW - 1, "win_rate": 0.5, "evidence_tickers": []}
    ]}
    result = apply_curation_operations(existing, ops, now="2026-05-27T12:00:00Z")
    assert result == []


def test_apply_curation_operations_never_drops_history_at_display_cap():
    existing = [
        {"id": f"o{i}", "regime": "BULL", "claim": f"c{i}", "sample_size": 5, "win_rate": 0.5,
         "first_seen": "2026-01-01T00:00:00Z", "last_updated": f"2026-05-{i+1:02d}T00:00:00Z"}
        for i in range(MAX_OBSERVATIONS_PER_PORTFOLIO)
    ]
    ops = {"retire": [], "update": [], "add": [
        {"regime": "BULL", "claim": "newest", "sample_size": 10, "win_rate": 0.8, "evidence_tickers": []}
    ]}
    result = apply_curation_operations(existing, ops, now="2026-05-27T12:00:00Z")
    assert len(result) == MAX_OBSERVATIONS_PER_PORTFOLIO + 1
    # Prompt display is capped; storage is not. Audit history survives.
    assert any(o["claim"] == "newest" for o in result)
    assert "o0" in {o["id"] for o in result}


def test_run_reflection_full_flow(tmp_path, monkeypatch):
    monkeypatch.setenv("MCR_DATA_DIR", str(tmp_path))
    _seed(tmp_path, "p1", observations=[
        {"id": "obs-existing-1", "regime": "BULL", "claim": "Existing", "sample_size": 10, "win_rate": 0.5,
         "first_seen": "2026-05-01T00:00:00Z", "last_updated": "2026-05-01T00:00:00Z"}
    ])
    config_bytes = json.dumps({
        "strategy_dna": "test dna",
        "scoring": {"default_weights": {"price_momentum": .25, "earnings_growth": .15,
                                            "quality": .15, "volume": .10,
                                            "volatility": .15, "value_timing": .20}},
    }, indent=2).encode()
    (tmp_path / "portfolios" / "p1" / "config.json").write_bytes(config_bytes)
    # Grounding contract: stats come from the ledger, so the ledger must exist.
    _seed_ledger(tmp_path, "p1", [
        ("NVDA", "2026-05-10", 500.0, 5.0),
        ("NVDA", "2026-05-15", 200.0, 2.0),
        ("NVDA", "2026-05-20", -100.0, -1.0),
        ("HIMX", "2026-05-12", 400.0, 4.0),
        ("NVEC", "2026-05-14", 300.0, 3.0),
        ("HIMX", "2026-05-22", -200.0, -2.0),
        ("X", "2026-05-16", 100.0, 1.0),
        ("Y", "2026-05-18", -100.0, -1.0),
        ("X", "2026-05-24", 200.0, 2.0),
    ])

    fake_client = MagicMock()
    fake_response = MagicMock()
    fake_response.content = [MagicMock(text=json.dumps({
        "retire": [],
        "update": [{"id": "obs-existing-1", "claim": "Refreshed claim", "sample_size": 15, "win_rate": 0.6, "evidence_tickers": ["NVDA"]}],
        "add": [{"regime": "BULL", "claim": "New BULL pattern with confirmation criterion", "sample_size": 5, "win_rate": 0.6, "evidence_tickers": ["HIMX","NVEC"]}],
        "add_shared": [{"regime": "ALL", "claim": "Cross-portfolio factor pattern", "sample_size": 22, "win_rate": 0.45, "evidence_tickers": ["X","Y"]}],
    }))]
    fake_client.messages.create.return_value = fake_response

    with patch("reflection.get_ai_client", return_value=fake_client):
        ok = run_reflection(
            portfolio_id="p1",
            regime="BULL",
            recent_trades=[{"ticker": "NVDA", "top_factors": [("price_momentum", 80)], "pnl_pct": 5.0, "holding_days": 8, "regime": "BULL",
                            "entry_date": "2026-05-20", "exit_date": "2026-05-28", "exit_reason": "TAKE_PROFIT",
                            "entry_reasoning": "AI demand thesis", "exit_summary": "Hit target", "pattern_tags": []}],
        )
    assert ok is True

    obs = read_observations("p1")
    original = next(o for o in obs if o["id"] == "obs-existing-1")
    refreshed = next(o for o in obs if o.get("supersedes") == "obs-existing-1")
    assert original["claim"] == "Existing"
    assert refreshed["claim"] == "Refreshed claim"
    # Model asserted n=15 win=0.6; the ledger says NVDA closed 3 times, 2 wins.
    assert refreshed["sample_size"] == 3
    assert refreshed["win_rate"] == pytest.approx(2 / 3)
    assert refreshed["stats_source"] == "ledger"
    new_obs = next(o for o in obs if o["claim"].startswith("New BULL pattern"))
    # Model asserted n=5; HIMX+NVEC have 3 closes (2 wins) in the ledger.
    assert new_obs["sample_size"] == 3
    assert new_obs["win_rate"] == pytest.approx(2 / 3)
    assert new_obs["stats_source"] == "ledger"
    assert new_obs["state"] == "SHADOW"

    shared = read_shared_observations()
    cross = next(o for o in shared if o["claim"] == "Cross-portfolio factor pattern")
    assert "p1" in cross.get("portfolios", [])
    # Model asserted n=22 win=0.45; X+Y have 3 closes (2 wins) in p1's ledger.
    assert cross["sample_size"] == 3
    assert cross["win_rate"] == pytest.approx(2 / 3)
    assert cross["stats_source"] == "ledger"
    assert cross["state"] == "SHADOW"
    assert (tmp_path / "portfolios" / "p1" / "config.json").read_bytes() == config_bytes


def test_run_reflection_fails_soft_on_api_error(tmp_path, monkeypatch):
    monkeypatch.setenv("MCR_DATA_DIR", str(tmp_path))
    (tmp_path / "portfolios" / "p1").mkdir(parents=True)
    fake_client = MagicMock()
    fake_client.messages.create.side_effect = Exception("rate limit")
    with patch("reflection.get_ai_client", return_value=fake_client):
        result = run_reflection(portfolio_id="p1", regime="BULL", recent_trades=[
            {"ticker": "X", "top_factors": [("price_momentum", 70)], "pnl_pct": 1.0, "holding_days": 5, "regime": "BULL",
             "entry_date": "2026-05-20", "exit_date": "2026-05-25", "exit_reason": "TAKE_PROFIT",
             "entry_reasoning": "", "exit_summary": "", "pattern_tags": []}
        ])
    assert result is False


def test_run_reflection_skips_when_no_trades(tmp_path, monkeypatch):
    monkeypatch.setenv("MCR_DATA_DIR", str(tmp_path))
    (tmp_path / "portfolios" / "p1").mkdir(parents=True)
    fake_client = MagicMock()
    with patch("reflection.get_ai_client", return_value=fake_client):
        result = run_reflection(portfolio_id="p1", regime="BULL", recent_trades=[])
    assert result is False
    fake_client.messages.create.assert_not_called()


def test_concurrent_shared_reflections_merge_instead_of_clobber(tmp_path, monkeypatch):
    monkeypatch.setenv("MCR_DATA_DIR", str(tmp_path))
    for portfolio_id in ("a", "b"):
        pdir = tmp_path / "portfolios" / portfolio_id
        pdir.mkdir(parents=True)
        (pdir / "config.json").write_text(json.dumps({"strategy_dna": portfolio_id}))
        _seed_ledger(tmp_path, portfolio_id, [
            (portfolio_id.upper(), "2026-05-01", 1, 1),
            (portfolio_id.upper(), "2026-05-02", 1, 1),
            (portfolio_id.upper(), "2026-05-03", -1, -1),
        ])

    ctx = multiprocessing.get_context("spawn")
    processes = [
        ctx.Process(target=_shared_writer_process, args=(str(tmp_path), "a", "claim a")),
        ctx.Process(target=_shared_writer_process, args=(str(tmp_path), "b", "claim b")),
    ]
    for process in processes:
        process.start()
    for process in processes:
        process.join(timeout=10)
        assert process.exitcode == 0

    claims = {item["claim"] for item in read_shared_observations()}
    assert claims == {"claim a", "claim b"}


def test_concurrent_same_desk_reflections_merge_instead_of_clobber(tmp_path, monkeypatch):
    monkeypatch.setenv("MCR_DATA_DIR", str(tmp_path))
    pdir = tmp_path / "portfolios" / "p1"
    pdir.mkdir(parents=True)
    (pdir / "config.json").write_text(json.dumps({"strategy_dna": "one desk"}))
    _seed_ledger(tmp_path, "p1", [
        ("A", "2026-05-01", 1, 1),
        ("A", "2026-05-02", 1, 1),
        ("A", "2026-05-03", -1, -1),
        ("B", "2026-05-01", 1, 1),
        ("B", "2026-05-02", 1, 1),
        ("B", "2026-05-03", -1, -1),
    ])

    ctx = multiprocessing.get_context("spawn")
    processes = [
        ctx.Process(target=_portfolio_writer_process, args=(str(tmp_path), "A", "claim a")),
        ctx.Process(target=_portfolio_writer_process, args=(str(tmp_path), "B", "claim b")),
    ]
    for process in processes:
        process.start()
    for process in processes:
        process.join(timeout=10)
        assert process.exitcode == 0

    claims = {item["claim"] for item in read_observations("p1")}
    assert claims == {"claim a", "claim b"}

# ─── Grounding (2026-07-09 integrity audit): stats come from the ledger ────────

def _ledger(tmp_path, rows):
    _seed_ledger(tmp_path, "p1", rows)


def test_ledger_stats_counts_trades_not_tickers(tmp_path, monkeypatch):
    monkeypatch.setenv("MCR_DATA_DIR", str(tmp_path))
    _ledger(tmp_path, [
        ("AAPL", "2026-05-01", 100.0, 2.0),
        ("AAPL", "2026-05-10", -50.0, -1.0),
        ("AAPL", "2026-05-20", 200.0, 4.0),
        ("MSFT", "2026-05-15", 300.0, 3.0),
    ])
    n, win_rate = ledger_stats("p1", ["AAPL"])
    assert n == 3                       # 3 closed trades, one ticker
    assert win_rate == pytest.approx(2 / 3)
    assert ledger_stats("p1", ["ZZZZ"]) is None      # no matching closes
    assert ledger_stats("p1", []) is None            # no evidence cited
    assert ledger_stats("nonexistent", ["AAPL"]) is None  # no ledger


def test_grounded_add_overrides_asserted_stats(tmp_path, monkeypatch):
    monkeypatch.setenv("MCR_DATA_DIR", str(tmp_path))
    _ledger(tmp_path, [
        ("HIMX", "2026-05-01", 100.0, 2.0),
        ("HIMX", "2026-05-10", 100.0, 1.0),
        ("NVEC", "2026-05-15", -100.0, -3.0),
    ])
    ops = {"retire": [], "update": [], "add": [
        # Model asserts a flattering n=20 win=0.9; ledger says 3 closes, 2 wins.
        {"regime": "BULL", "claim": "momentum works", "sample_size": 20,
         "win_rate": 0.9, "evidence_tickers": ["HIMX", "NVEC"]}
    ]}
    result = apply_curation_operations([], ops, now="2026-07-09T12:00:00Z",
                                       portfolio_id="p1")
    assert len(result) == 1
    assert result[0]["sample_size"] == 3
    assert result[0]["win_rate"] == pytest.approx(2 / 3)
    assert result[0]["stats_source"] == "ledger"


def test_grounded_add_rejected_without_ledger_evidence(tmp_path, monkeypatch):
    monkeypatch.setenv("MCR_DATA_DIR", str(tmp_path))
    _ledger(tmp_path, [("AAPL", "2026-05-01", 100.0, 2.0)])
    ops = {"retire": [], "update": [], "add": [
        # No evidence cited at all
        {"regime": "BULL", "claim": "no evidence", "sample_size": 10,
         "win_rate": 0.8, "evidence_tickers": []},
        # Evidence cited but only 1 close in the ledger (< MIN_SAMPLE_FOR_NEW)
        {"regime": "BULL", "claim": "thin evidence", "sample_size": 10,
         "win_rate": 0.8, "evidence_tickers": ["AAPL"]},
    ]}
    result = apply_curation_operations([], ops, now="2026-07-09T12:00:00Z",
                                       portfolio_id="p1")
    assert result == []


def test_grounded_update_keeps_prior_stats_without_ledger_backing(tmp_path, monkeypatch):
    monkeypatch.setenv("MCR_DATA_DIR", str(tmp_path))
    (tmp_path / "portfolios" / "p1").mkdir(parents=True)  # no post_mortems.csv
    existing = [{"id": "o1", "regime": "BULL", "claim": "old", "sample_size": 5,
                 "win_rate": 0.4, "first_seen": "2026-01-01T00:00:00Z",
                 "last_updated": "2026-01-01T00:00:00Z"}]
    ops = {"retire": [], "update": [
        {"id": "o1", "claim": "reworded", "sample_size": 50, "win_rate": 0.99,
         "evidence_tickers": ["GHOST"]}
    ], "add": []}
    result = apply_curation_operations(existing, ops, now="2026-07-09T12:00:00Z",
                                       portfolio_id="p1")
    original = next(o for o in result if o["id"] == "o1")
    revision = next(o for o in result if o.get("supersedes") == "o1")
    assert original["claim"] == "old"
    assert revision["claim"] == "reworded"
    assert revision["sample_size"] == 5        # asserted stats NOT taken
    assert revision["win_rate"] == 0.4


def test_format_observations_block_hides_unverified_even_if_state_is_corruptly_promoted():
    obs = [
        {"id": "a", "regime": "BULL", "claim": "grounded", "sample_size": 5,
         "win_rate": 0.6, "stats_source": "ledger", "state": "PROMOTED"},
        {"id": "b", "regime": "BULL", "claim": "legacy asserted", "sample_size": 9,
         "win_rate": 0.9, "state": "PROMOTED"},
    ]
    block = format_observations_block(obs, "BULL")
    assert "[a]" not in block
    assert "[b]" not in block
