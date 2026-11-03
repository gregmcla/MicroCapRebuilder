"""Review phase 7: a BUY row records heat and market cap as known at the buy.

`heat_at_entry` (COLD/WARM/HOT/SPIKING, from the ApeWisdom retail-attention
rank) and `market_cap_at_entry_m` (Yahoo marketCap, $ millions) used to be
filled only by a one-off backfill. Execution now fetches both before the desk
lock, against a deadline. Unknown means blank, never a guess, and the trade
never waits on either.
"""
import threading
import time

import pandas as pd
import pytest
import yfinance


@pytest.fixture(autouse=True)
def _no_claude_client(monkeypatch):
    import ai_review
    import reflection
    monkeypatch.setattr(ai_review, "get_ai_client", lambda: None)
    monkeypatch.setattr(reflection, "get_ai_client", lambda: None)


def _action(kind: str, ticker: str, shares: int, price: float) -> dict:
    return {
        "original": {
            "action_type": kind, "ticker": ticker, "shares": shares, "price": price,
            "stop_loss": price * 0.9, "take_profit": price * 1.3, "quant_score": 70,
            "factor_scores": {}, "regime": "BULL", "reason": "AI allocation",
            "proposal_id": f"proposal-{kind}-{ticker}",
        },
        "decision": "APPROVE", "confidence": 0.9, "ai_reasoning": "test",
    }


def _execute(sp, *actions):
    from unified_analysis import execute_approved_actions
    analysis = {"approved": list(actions), "modified": [], "ai_mode": "claude",
                "portfolio_context": {"sector_map": {"ZZZT": "Energy", "HELD": "Energy"}}}
    return execute_approved_actions(analysis, portfolio_id=sp.portfolio_id)


def _ledger(sp) -> pd.DataFrame:
    return pd.read_csv(sp.transactions_path(), keep_default_na=False, dtype=str)


def _row(sp, ticker: str, action: str) -> pd.Series:
    ledger = _ledger(sp)
    rows = ledger[(ledger["ticker"] == ticker) & (ledger["action"] == action)]
    assert len(rows) == 1
    return rows.iloc[0]


@pytest.fixture
def desk(seed_portfolio, mock_yfinance, mock_public_com):
    mock_yfinance.prices = {"ZZZT": 50.0, "HELD": 20.0}
    mock_public_com.prices = {"ZZZT": 50.0, "HELD": 20.0}
    return seed_portfolio(starting_capital=100_000.0, config_overrides={"ai_driven": True})


@pytest.fixture
def social_on(monkeypatch):
    monkeypatch.delenv("DISABLE_SOCIAL", raising=False)


def _yahoo(monkeypatch, info):
    class Ticker:
        def __init__(self, symbol):
            self.info = info

    monkeypatch.setattr(yfinance, "Ticker", Ticker)


def _ape(monkeypatch, ranks):
    import social_sentiment
    monkeypatch.setattr(
        social_sentiment, "fetch_ape_rank_map",
        lambda: {t: {"rank": r, "mentions": 1, "upvotes": 1} for t, r in ranks.items()},
    )


def test_a_buy_records_heat_and_market_cap(desk, social_on, monkeypatch):
    _yahoo(monkeypatch, {"sector": "Energy", "marketCap": 412_345_678})
    _ape(monkeypatch, {"ZZZT": 7})
    assert _execute(desk, _action("BUY", "ZZZT", 20, 50.0))["executed"] == 1
    row = _row(desk, "ZZZT", "BUY")
    assert row["heat_at_entry"] == "SPIKING"
    assert float(row["market_cap_at_entry_m"]) == 412.35


def test_an_unranked_ticker_is_cold_when_apewisdom_answered(desk, social_on, monkeypatch):
    _yahoo(monkeypatch, {"marketCap": 90_000_000})
    _ape(monkeypatch, {"OTHER": 3})
    _execute(desk, _action("BUY", "ZZZT", 20, 50.0))
    assert _row(desk, "ZZZT", "BUY")["heat_at_entry"] == "COLD"


def test_when_nothing_is_available_both_columns_are_blank_and_the_buy_books(desk, social_on, monkeypatch):
    import social_sentiment

    def down():
        raise RuntimeError("apewisdom unreachable")

    monkeypatch.setattr(social_sentiment, "fetch_ape_rank_map", down)
    # The suite's offline Yahoo raises on .info.
    result = _execute(desk, _action("BUY", "ZZZT", 20, 50.0))
    assert result["executed"] == 1
    row = _row(desk, "ZZZT", "BUY")
    assert row["heat_at_entry"] == ""
    assert row["market_cap_at_entry_m"] == ""


def test_an_empty_apewisdom_answer_is_not_read_as_cold(desk, social_on, monkeypatch):
    _yahoo(monkeypatch, {"marketCap": 90_000_000})
    _ape(monkeypatch, {})
    _execute(desk, _action("BUY", "ZZZT", 20, 50.0))
    row = _row(desk, "ZZZT", "BUY")
    assert row["heat_at_entry"] == ""
    assert float(row["market_cap_at_entry_m"]) == 90.0


@pytest.mark.parametrize("cap", [None, 0, -5, float("nan"), "n/a"])
def test_an_unusable_market_cap_is_blank(desk, monkeypatch, cap):
    _yahoo(monkeypatch, {"sector": "Energy", "marketCap": cap})
    _execute(desk, _action("BUY", "ZZZT", 20, 50.0))
    assert _row(desk, "ZZZT", "BUY")["market_cap_at_entry_m"] == ""


def test_the_social_switch_leaves_heat_blank(desk, monkeypatch):
    # DISABLE_SOCIAL is on for the whole integration suite.
    import social_sentiment

    def refuse():
        raise AssertionError("ApeWisdom was called although DISABLE_SOCIAL is set")

    monkeypatch.setattr(social_sentiment, "fetch_ape_rank_map", refuse)
    _yahoo(monkeypatch, {"marketCap": 90_000_000})
    _execute(desk, _action("BUY", "ZZZT", 20, 50.0))
    row = _row(desk, "ZZZT", "BUY")
    assert row["heat_at_entry"] == ""
    assert float(row["market_cap_at_entry_m"]) == 90.0


def test_hung_lookups_never_delay_the_trade_past_the_deadline(desk, social_on, monkeypatch):
    import social_sentiment
    import unified_analysis
    release = threading.Event()

    class Ticker:
        def __init__(self, symbol):
            pass

        @property
        def info(self):
            release.wait(30)
            return {"marketCap": 1_000_000_000}

    def hung():
        release.wait(30)
        return {"ZZZT": {"rank": 1}}

    monkeypatch.setattr(yfinance, "Ticker", Ticker)
    monkeypatch.setattr(social_sentiment, "fetch_ape_rank_map", hung)
    monkeypatch.setattr(unified_analysis, "_BUY_LOOKUP_DEADLINE_S", 0.2)
    started = time.monotonic()
    try:
        result = _execute(desk, _action("BUY", "ZZZT", 20, 50.0))
    finally:
        release.set()
    assert result["executed"] == 1
    assert time.monotonic() - started < 10
    row = _row(desk, "ZZZT", "BUY")
    assert row["heat_at_entry"] == ""
    assert row["market_cap_at_entry_m"] == ""


def test_the_lookups_finish_before_the_ledger_row_is_written(desk, social_on, monkeypatch):
    seen_in_ledger: list[bool] = []

    class Ticker:
        def __init__(self, symbol):
            self.symbol = symbol

        @property
        def info(self):
            ledger = pd.read_csv(desk.transactions_path())
            seen_in_ledger.append(self.symbol in ledger["ticker"].astype(str).tolist())
            return {"marketCap": 90_000_000}

    monkeypatch.setattr(yfinance, "Ticker", Ticker)
    _ape(monkeypatch, {})
    _execute(desk, _action("BUY", "ZZZT", 20, 50.0))
    assert seen_in_ledger == [False]


def test_a_sell_gets_neither_column_and_triggers_no_lookup(desk, social_on, monkeypatch):
    desk2 = desk
    # Hold HELD first, then sell it.
    _yahoo(monkeypatch, {"marketCap": 90_000_000})
    _ape(monkeypatch, {})
    _execute(desk2, _action("BUY", "HELD", 20, 20.0))

    def refuse(symbol):
        raise AssertionError(f"looked up {symbol} for a sell")

    import social_sentiment
    monkeypatch.setattr(yfinance, "Ticker", refuse)
    monkeypatch.setattr(social_sentiment, "fetch_ape_rank_map", lambda: (_ for _ in ()).throw(AssertionError("heat fetched for a sell")))
    result = _execute(desk2, _action("SELL", "HELD", 20, 20.0))
    assert result["executed"] == 1
    row = _row(desk2, "HELD", "SELL")
    assert row["heat_at_entry"] == ""
    assert row["market_cap_at_entry_m"] == ""


def test_entry_columns_unit():
    from entry_signals import BuyFacts, entry_columns, market_cap_m_from_info, sector_from_info
    assert entry_columns("abc", BuyFacts(info={"ABC": {"marketCap": 1_234_567_890}}, heat={"ABC": "HOT"})) == {
        "heat_at_entry": "HOT", "market_cap_at_entry_m": 1234.57}
    assert entry_columns("ABC", None) == {"heat_at_entry": "", "market_cap_at_entry_m": ""}
    assert market_cap_m_from_info({"marketCap": float("inf")}) is None
    assert sector_from_info({"quoteType": "etf"}) == "ETF"
    assert sector_from_info({"sector": " Tech "}) == "Tech"
    assert sector_from_info(None) == ""


def _post_manual_buy(desk):
    from fastapi.testclient import TestClient
    from api.main import app
    # The route reads its price through portfolio_state.fetch_prices_batch,
    # which the desk fixture's mock_yfinance already answers (ZZZT = 50.0).
    return TestClient(app).post(f"/api/{desk.portfolio_id}/buy", json={"ticker": "ZZZT", "shares": 20})


def test_a_manual_buy_records_both_columns(desk, social_on, monkeypatch):
    _yahoo(monkeypatch, {"marketCap": 60_000_000})
    _ape(monkeypatch, {"ZZZT": 40})
    response = _post_manual_buy(desk)
    assert response.status_code == 200, response.text
    row = _row(desk, "ZZZT", "BUY")
    assert row["heat_at_entry"] == "HOT"
    assert float(row["market_cap_at_entry_m"]) == 60.0


def test_a_manual_buy_books_with_blanks_when_the_lookups_fail(desk, social_on, monkeypatch):
    import social_sentiment
    monkeypatch.setattr(social_sentiment, "fetch_ape_rank_map",
                        lambda: (_ for _ in ()).throw(RuntimeError("down")))
    response = _post_manual_buy(desk)
    assert response.status_code == 200, response.text
    row = _row(desk, "ZZZT", "BUY")
    assert row["heat_at_entry"] == ""
    assert row["market_cap_at_entry_m"] == ""
