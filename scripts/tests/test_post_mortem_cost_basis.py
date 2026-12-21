#!/usr/bin/env python3
"""Post-mortem cost basis is per open episode, and PM reasoning is stored whole.

A re-entered ticker used to be costed against the average of every buy it ever
had (earlier, already-closed round trips included) with days held counted from
the last buy. Live measurement: 65 of 936 matched post-mortems off by >0.5 pt,
19 with win/loss flipped.
"""
import csv
import json
import sys
from pathlib import Path
from types import SimpleNamespace

import pandas as pd
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import post_mortem  # noqa: E402
import restate_post_mortem_cost_basis as restate  # noqa: E402
import unified_analysis as ua  # noqa: E402


def _row(tx_id, action, date, shares, price, ticker="DFIN"):
    return {"transaction_id": tx_id, "date": date, "ticker": ticker, "action": action,
            "shares": shares, "price": price, "total_value": shares * price,
            "reason": "SIGNAL", "regime_at_entry": "BULL", "composite_score": 70,
            "signal_rank": 1, "factor_scores": "{}"}


def _ledger(*rows):
    return pd.DataFrame(list(rows))


# ── the pure function ──────────────────────────────────────────────────────────

def test_single_round_trip_is_the_average_of_its_buys():
    bases = ua.sell_cost_bases(_ledger(
        _row("b1", "BUY", "2026-01-02", 100, 50.0),
        _row("b2", "BUY", "2026-01-09", 100, 70.0),
        _row("s1", "SELL", "2026-01-20", 200, 65.0),
    ))
    b = bases["s1"]
    assert b["avg_cost"] == pytest.approx(60.0)
    assert b["episode_start"] == "2026-01-02"      # first buy, not the last one
    assert b["last_buy"]["transaction_id"] == "b2"
    assert b["prior_closed"] == 0 and not b["oversold"]


def test_reentry_after_flat_ignores_the_closed_round_trip():
    bases = ua.sell_cost_bases(_ledger(
        _row("b1", "BUY", "2026-01-02", 100, 10.0),
        _row("s1", "SELL", "2026-01-10", 100, 12.0),
        _row("b2", "BUY", "2026-02-01", 50, 40.0),
        _row("s2", "SELL", "2026-02-15", 50, 39.0),
    ))
    assert bases["s1"]["avg_cost"] == pytest.approx(10.0)
    second = bases["s2"]
    assert second["avg_cost"] == pytest.approx(40.0)        # not (100*10+50*40)/150
    assert second["episode_start"] == "2026-02-01"
    assert second["prior_closed"] == 1


def test_partial_sells_do_not_change_average_cost():
    bases = ua.sell_cost_bases(_ledger(
        _row("b1", "BUY", "2026-03-01", 100, 20.0),
        _row("s1", "SELL", "2026-03-05", 40, 30.0),
        _row("b2", "BUY", "2026-03-06", 60, 30.0),      # 60 held @20, add 60 @30
        _row("s2", "SELL", "2026-03-09", 120, 25.0),
    ))
    assert bases["s1"]["avg_cost"] == pytest.approx(20.0)
    assert bases["s2"]["avg_cost"] == pytest.approx(25.0)   # (60*20 + 60*30) / 120
    assert bases["s2"]["episode_start"] == "2026-03-01"
    assert bases["s2"]["prior_closed"] == 0                 # never went flat in between


def test_same_date_ties_follow_file_order():
    # Sell, then a re-buy, all on one date: the sale is costed before the re-buy.
    sell_first = ua.sell_cost_bases(_ledger(
        _row("b1", "BUY", "2026-04-01", 10, 5.0),
        _row("s1", "SELL", "2026-04-02", 10, 6.0),
        _row("b2", "BUY", "2026-04-02", 10, 9.0),
    ))
    assert sell_first["s1"]["avg_cost"] == pytest.approx(5.0)
    # Same rows, buy written first: it is part of the open position at the sale.
    buy_first = ua.sell_cost_bases(_ledger(
        _row("b1", "BUY", "2026-04-01", 10, 5.0),
        _row("b2", "BUY", "2026-04-02", 10, 9.0),
        _row("s1", "SELL", "2026-04-02", 10, 6.0),
    ))
    assert buy_first["s1"]["avg_cost"] == pytest.approx(7.0)


def test_tickers_are_independent_and_unknown_sells_have_no_basis():
    bases = ua.sell_cost_bases(_ledger(
        _row("b1", "BUY", "2026-05-01", 10, 5.0, ticker="AAA"),
        _row("s0", "SELL", "2026-05-02", 10, 6.0, ticker="ZZZ"),   # nothing held
        _row("s1", "SELL", "2026-05-03", 10, 7.0, ticker="AAA"),
    ))
    assert "s0" not in bases
    assert bases["s1"]["avg_cost"] == pytest.approx(5.0)


def test_add_and_trim_rows_count_as_buys_and_sells():
    bases = ua.sell_cost_bases(_ledger(
        _row("b1", "BUY", "2026-05-01", 10, 10.0),
        _row("a1", "ADD", "2026-05-02", 10, 20.0),
        _row("t1", "TRIM", "2026-05-03", 10, 18.0),
        _row("s1", "SELL", "2026-05-04", 10, 18.0),
    ))
    assert bases["t1"]["avg_cost"] == pytest.approx(15.0)
    assert bases["s1"]["avg_cost"] == pytest.approx(15.0)


# ── the call site ──────────────────────────────────────────────────────────────

@pytest.fixture
def captured(monkeypatch, tmp_path):
    monkeypatch.setattr(post_mortem, "TRANSACTIONS_FILE", tmp_path / "none.csv")
    monkeypatch.setattr(post_mortem, "RATIONALES_FILE", tmp_path / "none.jsonl")
    saved = []
    monkeypatch.setattr(ua, "save_post_mortem",
                        lambda pm, portfolio_id=None: saved.append(pm))
    return saved


def test_call_site_costs_a_reentry_sell_from_its_own_episode(captured):
    # The DFIN shape: a cheap closed trip, then a re-entry that ends slightly down.
    ledger = _ledger(
        _row("b1", "BUY", "2026-01-02", 100, 10.0),
        _row("s1", "SELL", "2026-01-10", 100, 14.0),
        _row("b2", "BUY", "2026-11-01", 100, 50.0),
        _row("s2", "SELL", "2026-11-20", 100, 49.5),
    )
    state = SimpleNamespace(transactions=ledger)
    sell_tx = ledger.iloc[3].to_dict()
    ua._write_post_mortems(state, [(None, sell_tx)], {"regime": "BULL"}, "desk")
    (pm,) = captured
    assert pm.entry_price == pytest.approx(50.0)
    assert pm.pnl == pytest.approx(-50.0) and pm.pnl_pct == pytest.approx(-1.0)
    assert pm.holding_days == 19                    # from 2026-11-01, not 2026-01-02
    assert pm.buy_transaction_id == "b2"


def test_call_site_counts_days_from_the_first_buy_of_the_episode(captured):
    ledger = _ledger(
        _row("b1", "BUY", "2026-06-01", 100, 10.0),
        _row("b2", "BUY", "2026-06-25", 100, 12.0),
        _row("s1", "SELL", "2026-07-01", 200, 11.0),
    )
    ua._write_post_mortems(SimpleNamespace(transactions=ledger),
                           [(None, ledger.iloc[2].to_dict())], {"regime": "BULL"}, "desk")
    (pm,) = captured
    assert pm.holding_days == 30
    assert pm.entry_price == pytest.approx(11.0) and pm.pnl == pytest.approx(0.0)


def test_call_site_prices_a_sale_written_before_a_same_batch_rebuy(captured):
    # sell + re-buy of one name in one execute: both are in the ledger when the
    # post-mortem runs; the re-buy must not be averaged into the sale's basis.
    ledger = _ledger(
        _row("b1", "BUY", "2026-08-01", 10, 5.0),
        _row("s1", "SELL", "2026-08-10", 10, 6.0),
        _row("b2", "BUY", "2026-08-10", 10, 9.0),
    )
    ua._write_post_mortems(SimpleNamespace(transactions=ledger),
                           [(None, ledger.iloc[1].to_dict())], {"regime": "BULL"}, "desk")
    (pm,) = captured
    assert pm.entry_price == pytest.approx(5.0)
    assert pm.pnl == pytest.approx(10.0)


def test_call_site_falls_back_to_all_buys_when_the_ledger_shows_no_position(captured):
    # The sale is not in the ledger rows: old behaviour (all-buys average), not a crash.
    ledger = _ledger(_row("b1", "BUY", "2026-08-01", 10, 5.0),
                     _row("b2", "BUY", "2026-08-02", 10, 7.0))
    sell_tx = _row("sX", "SELL", "2026-08-10", 20, 8.0)
    ua._write_post_mortems(SimpleNamespace(transactions=ledger),
                           [(None, sell_tx)], {"regime": "BULL"}, "desk")
    (pm,) = captured
    assert pm.entry_price == pytest.approx(6.0)


# ── PM reasoning is stored up to the contract's limit ──────────────────────────

def _rationale(reasoning):
    reviewed = SimpleNamespace(decision="APPROVE", confidence=0.8, ai_reasoning=reasoning,
                               ai_model="m")
    action = SimpleNamespace(factor_scores={}, mandate_fit=None, reason="", regime="BULL",
                             ticker="ASML")
    quotes = SimpleNamespace(quote_times={}, quote_sources={}, quote_provenance={},
                             public_tickers=set())
    return json.loads(ua._trade_rationale_json(reviewed, action, quotes=quotes,
                                               _off_session=False))["ai_reasoning"]


def test_reasoning_limit_is_the_contract_limit():
    from pm_contract import ACTION
    assert ua._PM_REASONING_MAX_CHARS == ACTION["reasoning"]["maxLength"] == 1200


def test_a_contract_length_thesis_is_stored_whole():
    thesis = "x" * 1199 + "."
    assert _rationale(thesis) == thesis
    assert len(_rationale("y" * 1200)) == 1200
    assert len(_rationale("z" * 5000)) == 1200      # beyond the contract is still bounded


# ── the restatement script ─────────────────────────────────────────────────────

def _pm_row(tx_id, ticker, entry, exit_price, shares, days, close_date):
    pnl = (exit_price - entry) * shares
    return {
        "transaction_id": tx_id, "buy_transaction_id": "bx", "ticker": ticker,
        "close_date": close_date, "entry_price": entry, "exit_price": exit_price,
        "pnl": round(pnl, 2), "pnl_pct": round((exit_price - entry) / entry * 100, 2),
        "exit_reason": "SIGNAL", "holding_days": days, "regime_at_entry": "BULL",
        "regime_at_exit": "BULL", "composite_score_at_entry": 70.0,
        "signal_rank_at_entry": 1, "summary": "Profitable exit, with, commas",
        "what_worked": '["a \\"quoted\\" thing"]', "what_failed": "[]",
        "pattern_tags": "[]", "recommendation": "Continue",
    }


@pytest.fixture
def data_dir(tmp_path):
    root = tmp_path / "data"
    desk = root / "portfolios" / "desk"
    desk.mkdir(parents=True)
    ledger = _ledger(
        _row("b0", "BUY", "2026-01-02", 100, 10.0, ticker="OLD"),
        _row("s0", "SELL", "2026-01-30", 100, 11.0, ticker="OLD"),
        _row("b1", "BUY", "2026-01-02", 100, 10.0),
        _row("s1", "SELL", "2026-01-10", 100, 14.0),
        _row("b2", "BUY", "2026-11-01", 100, 50.0),
        _row("s2", "SELL", "2026-11-20", 100, 49.5),
    )
    ledger.to_csv(desk / "transactions.csv", index=False)
    old_avg = (100 * 10.0 + 100 * 50.0) / 200      # what the old code stored for s2: 30
    pms = [
        _pm_row("s0", "OLD", 10.0, 11.0, 100, 28, "2026-01-30"),           # already right
        _pm_row("s1", "DFIN", 10.0, 14.0, 100, 8, "2026-01-10"),           # already right
        _pm_row("s2", "DFIN", old_avg, 49.5, 100, 19, "2026-11-20"),       # re-entry: wrong
        _pm_row("gone", "ZZZ", 1.0, 2.0, 10, 3, "2026-02-01"),             # not in ledger
    ]
    pd.DataFrame(pms).to_csv(desk / "post_mortems.csv", index=False)
    return root


def _read(path):
    with open(path, newline="") as fh:
        return list(csv.DictReader(fh))


def test_restate_dry_run_reports_and_writes_nothing(data_dir, capsys):
    pm_file = data_dir / "portfolios" / "desk" / "post_mortems.csv"
    before = pm_file.read_bytes()
    assert restate.main(["--data-dir", str(data_dir)]) == 0
    out = capsys.readouterr().out
    assert "DRY RUN" in out
    assert "3 matched to the ledger" in out and "1 re-entry sells" in out
    assert "1 would change (1 >0.5pt, 1 >2pt, 1 win/loss flips)" in out
    assert "re-entry" in out and "DFIN" in out
    assert pm_file.read_bytes() == before
    assert not list(pm_file.parent.glob("*.pre-costbasis-*"))


def test_restate_apply_rewrites_only_changed_rows_and_keeps_the_original(data_dir):
    desk = data_dir / "portfolios" / "desk"
    pm_file = desk / "post_mortems.csv"
    before_bytes = pm_file.read_bytes()
    before = _read(pm_file)
    assert restate.main(["--data-dir", str(data_dir), "--portfolio", "desk", "--apply"]) == 0

    (backup,) = desk.glob("post_mortems.csv.pre-costbasis-*")
    assert backup.read_bytes() == before_bytes
    after = _read(pm_file)
    assert len(after) == len(before) == 4                      # no row added or removed
    for i in (0, 1, 3):                                         # untouched rows are identical
        assert after[i] == before[i]
    fixed = after[2]
    assert float(fixed["entry_price"]) == pytest.approx(50.0)
    assert float(fixed["pnl"]) == pytest.approx(-50.0)
    assert float(fixed["pnl_pct"]) == pytest.approx(-1.0)
    assert int(fixed["holding_days"]) == 19
    for col in before[2]:                                       # every other column intact
        if col not in restate.CHANGED_COLUMNS:
            assert fixed[col] == before[2][col]
    assert not list(desk.glob("*.tmp"))


def test_restate_is_idempotent(data_dir):
    restate.main(["--data-dir", str(data_dir), "--apply"])
    pm_file = data_dir / "portfolios" / "desk" / "post_mortems.csv"
    once = pm_file.read_bytes()
    restate.main(["--data-dir", str(data_dir), "--apply"])
    assert pm_file.read_bytes() == once
    assert len(list(pm_file.parent.glob("*.pre-costbasis-*"))) == 1   # nothing left to restate


def test_restate_leaves_a_row_alone_when_the_ledger_exit_price_differs(data_dir):
    desk = data_dir / "portfolios" / "desk"
    df = pd.read_csv(desk / "post_mortems.csv")
    df.loc[df["transaction_id"] == "s2", "exit_price"] = 55.0
    df.to_csv(desk / "post_mortems.csv", index=False)
    before = (desk / "post_mortems.csv").read_bytes()
    restate.main(["--data-dir", str(data_dir), "--apply"])
    assert (desk / "post_mortems.csv").read_bytes() == before


def test_restate_skips_a_desk_without_both_files(tmp_path, capsys):
    (tmp_path / "portfolios" / "empty").mkdir(parents=True)
    assert restate.main(["--data-dir", str(tmp_path)]) == 0
    assert "skipped" in capsys.readouterr().out
