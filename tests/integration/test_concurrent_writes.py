"""
Concurrency guards for the money-path read-modify-write cycle (2026-07-05 audit C2).

The bug class: portfolio_lock serialized only the *write*, but every writer
rebuilt the file from state loaded *before* acquiring it — so two concurrent
writers (API execute vs cron, or two execute modes) produced last-writer-wins
ledger erasure. These tests pin the fixed contract:

  1. portfolio_lock is reentrant (an outer RMW lock + inner save lock must not
     self-deadlock).
  2. save_transactions_batch appends to the ON-DISK ledger under the lock —
     a save from stale in-memory state can never erase rows another writer
     added in between.
  3. Two truly parallel execute_approved_actions calls both land in the ledger
     with consistent cash (real parallel calls, per the project race-fix rule).
"""
import threading

import pandas as pd
import pytest

from fixtures.seed_portfolio import PIPELINE_STATUS_DIR  # noqa: F401  (path setup)


def _proposed_buy(ticker, shares, price, stop, target):
    return {
        "original": {
            "action_type": "BUY", "ticker": ticker, "shares": shares,
            "price": price, "stop_loss": stop, "take_profit": target,
            "quant_score": 70, "factor_scores": {}, "regime": "BULL",
            "reason": "AI allocation", "proposal_id": f"proposal-buy-{ticker}",
        },
        "decision": "APPROVE", "confidence": 0.9, "ai_reasoning": "test",
    }


def _analysis(approved):
    return {"approved": approved, "modified": [], "ai_mode": "claude"}


def _tx(ticker, txid, shares=10, price=100.0):
    return {
        "transaction_id": txid, "date": "2026-07-05T10:00:00",
        "ticker": ticker, "action": "BUY", "shares": shares, "price": price,
        "total_value": shares * price, "stop_loss": 90.0, "take_profit": 120.0,
        "reason": "SIGNAL", "regime_at_entry": "BULL", "composite_score": 70.0,
        "factor_scores": "{}", "signal_rank": 1, "trade_rationale": "{}",
    }


# ── 1. Lock reentrancy ────────────────────────────────────────────────────────


def test_portfolio_lock_is_reentrant(seed_portfolio):
    """Nested portfolio_lock in one thread must not self-deadlock."""
    from portfolio_lock import portfolio_lock

    sp = seed_portfolio(starting_capital=10_000.0)
    done = threading.Event()

    def nested():
        with portfolio_lock(sp.portfolio_id):
            with portfolio_lock(sp.portfolio_id):  # would deadlock pre-fix
                done.set()

    t = threading.Thread(target=nested, daemon=True)
    t.start()
    t.join(timeout=5)
    assert done.is_set(), "nested portfolio_lock deadlocked (lock is not reentrant)"


def test_portfolio_lock_still_excludes_other_threads(seed_portfolio):
    """Reentrancy must not weaken cross-thread exclusion."""
    from portfolio_lock import portfolio_lock
    import time

    sp = seed_portfolio(starting_capital=10_000.0)
    order = []
    a_inside = threading.Event()
    release_a = threading.Event()

    def holder():
        with portfolio_lock(sp.portfolio_id):
            a_inside.set()
            release_a.wait(timeout=5)
            order.append("A-exit")

    def contender():
        a_inside.wait(timeout=5)
        with portfolio_lock(sp.portfolio_id):
            order.append("B-enter")

    ta = threading.Thread(target=holder, daemon=True)
    tb = threading.Thread(target=contender, daemon=True)
    ta.start()
    tb.start()
    a_inside.wait(timeout=5)
    time.sleep(0.2)  # give B a chance to (incorrectly) enter
    assert order == [], "second thread entered while first held the lock"
    release_a.set()
    ta.join(timeout=5)
    tb.join(timeout=5)
    assert order == ["A-exit", "B-enter"]


# ── 2. Stale-state save must not erase ledger rows (deterministic repro) ─────


def test_stale_state_save_does_not_erase_ledger_rows(seed_portfolio):
    """
    The exact audit scenario, deterministically: writer B saves from state
    loaded BEFORE writer A's save. Pre-fix, B's full-ledger rewrite erases
    A's transaction. Post-fix, save appends to the on-disk ledger under the
    lock, so both rows survive regardless of staleness.
    """
    from portfolio_state import load_portfolio_state, save_transactions_batch

    sp = seed_portfolio(starting_capital=100_000.0)

    state_a = load_portfolio_state(fetch_prices=False, portfolio_id=sp.portfolio_id)
    state_b = load_portfolio_state(fetch_prices=False, portfolio_id=sp.portfolio_id)

    save_transactions_batch(state_a, [_tx("AAAA", "tx-from-a")])
    save_transactions_batch(state_b, [_tx("BBBB", "tx-from-b")])  # stale state!

    ledger = pd.read_csv(sp.transactions_path())
    ids = set(ledger["transaction_id"])
    assert "tx-from-a" in ids, "writer A's transaction was ERASED by a stale-state save"
    assert "tx-from-b" in ids
    assert len(ledger) == 2


def test_save_returns_state_reflecting_full_ledger(seed_portfolio):
    """The returned state's cash must be computed from the true on-disk ledger."""
    from portfolio_state import load_portfolio_state, save_transactions_batch

    sp = seed_portfolio(starting_capital=100_000.0)
    state_a = load_portfolio_state(fetch_prices=False, portfolio_id=sp.portfolio_id)
    state_b = load_portfolio_state(fetch_prices=False, portfolio_id=sp.portfolio_id)

    save_transactions_batch(state_a, [_tx("AAAA", "tx-a", shares=10, price=100.0)])  # -1000
    new_b = save_transactions_batch(state_b, [_tx("BBBB", "tx-b", shares=20, price=50.0)])  # -1000

    assert new_b.cash == pytest.approx(98_000.0), (
        f"cash {new_b.cash} ignores the other writer's row — computed from stale ledger"
    )


# ── 3. Real parallel executes (project rule: race fixes need parallel tests) ─


def test_parallel_executes_both_land_in_ledger(
    seed_portfolio, mock_yfinance, mock_public_com
):
    """Two concurrent execute_approved_actions: no lost rows, consistent cash."""
    from unified_analysis import execute_approved_actions

    mock_yfinance.prices = {"AAPL": 100.0, "MSFT": 200.0}
    mock_public_com.prices = {"AAPL": 100.0, "MSFT": 200.0}

    sp = seed_portfolio(
        starting_capital=1_000_000.0,
        config_overrides={"ai_driven": True},
    )

    analyses = [
        _analysis([_proposed_buy("AAPL", 100, 100.0, 90.0, 120.0)]),   # -$10,000
        _analysis([_proposed_buy("MSFT", 50, 200.0, 180.0, 240.0)]),   # -$10,000
    ]
    barrier = threading.Barrier(2)
    errors = []

    def run(analysis):
        try:
            barrier.wait(timeout=5)
            execute_approved_actions(analysis, portfolio_id=sp.portfolio_id)
        except Exception as e:  # pragma: no cover - failure detail
            errors.append(e)

    threads = [threading.Thread(target=run, args=(a,), daemon=True) for a in analyses]
    for t in threads:
        t.start()
    for t in threads:
        t.join(timeout=60)

    assert not errors, f"execute raised: {errors}"

    ledger = pd.read_csv(sp.transactions_path())
    assert set(ledger["ticker"]) == {"AAPL", "MSFT"}, (
        f"lost update — ledger only has {set(ledger['ticker'])}"
    )
    assert len(ledger) == 2

    positions = pd.read_csv(sp.positions_path())
    assert set(positions["ticker"]) == {"AAPL", "MSFT"}, (
        f"positions clobbered — only {set(positions['ticker'])} survived"
    )

    # Cash must reflect BOTH buys: 1,000,000 - 10,000 - 10,000
    from portfolio_state import load_portfolio_state
    final = load_portfolio_state(fetch_prices=False, portfolio_id=sp.portfolio_id)
    assert final.cash == pytest.approx(980_000.0), (
        f"cash {final.cash} inconsistent with both trades landing"
    )

    # Ledger↔positions reconciliation (the 2026-06-29 double-execute left
    # phantom sells in a live ledger for 6 days): after any execute, the
    # position table must be exactly reproducible by replaying the ledger.
    from verify_ledger import verify_portfolio
    problems = verify_portfolio(sp.portfolio_id)
    assert problems == [], f"ledger does not reconcile with positions: {problems}"
