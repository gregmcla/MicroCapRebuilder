import json

from evaluation_check import main
from evaluation_ledger import EventDraft, EventType, append_event


def test_ledger_cli_is_read_only_and_reports_chain_health(tmp_path, capsys):
    path = tmp_path / "ledger.jsonl"
    append_event(
        EventDraft(
            portfolio_id="desk",
            trace_id="trace",
            event_type=EventType.CYCLE_OPENED,
            occurred_at="2026-07-29T12:00:00+00:00",
            payload={"decision_session_date": "2026-07-29", "analyze_mode": "test"},
        ),
        path,
    )
    before = path.read_bytes()
    assert main(["ledger", str(path)]) == 0
    assert json.loads(capsys.readouterr().out)["ok"] is True
    assert path.read_bytes() == before


def test_counterfactual_cli_retains_missing_and_withholds_sparse_claim(tmp_path, capsys):
    path = tmp_path / "counterfactual.json"
    path.write_text(
        json.dumps(
            {
                "cases": [
                    {
                        "case_id": "c1",
                        "portfolio_id": "desk",
                        "trace_id": "trace",
                        "cohort": "full_board",
                        "member_id": "m1",
                        "symbol": "MISSING",
                        "decision_session_date": "2026-07-24",
                        "horizon_sessions": 1,
                    }
                ],
                "bars_by_symbol": {},
                "benchmark_bars_by_symbol": {
                    "SPY": [
                        {
                            "session_date": "2026-07-27",
                            "adjusted_open": 100,
                            "adjusted_close": 101,
                        }
                    ]
                },
            }
        )
    )
    assert main(["counterfactual", str(path)]) == 0
    output = json.loads(capsys.readouterr().out)
    assert output["outcomes"][0]["status"] == "MISSING_ASSET_BARS"
    assert output["claims"][0]["claim_eligible"] is False


def test_promotion_cli_never_auto_promotes(tmp_path, capsys):
    path = tmp_path / "promotion.json"
    observations = []
    for index in range(20):
        observations.append(
            {
                "observation_id": f"o{index}",
                "trace_id": f"t{index}",
                "proposal_id": None,
                "decision_at": f"2026-07-{2 + index:02d}T12:00:00+00:00",
                "outcome_at": f"2026-08-{2 + index:02d}T12:00:00+00:00",
                "block_id": f"b{index}",
                "value": 2.0,
            }
        )
    path.write_text(
        json.dumps(
            {
                    "hypothesis": {
                        "hypothesis_id": "h1",
                        "frozen_at": "2026-07-01T00:00:00+00:00",
                        "metric": "alpha_pct",
                        "discovery_observation_ids": ["discovery-o"],
                        "discovery_trace_ids": ["discovery-trace"],
                    },
                "validation_observations": observations,
                "settings": {"resamples": 300},
            }
        )
    )
    assert main(["promotion", str(path)]) == 0
    output = json.loads(capsys.readouterr().out)
    assert output["status"] == "ELIGIBLE_FOR_HUMAN_REVIEW"
    assert output["auto_promote"] is False
