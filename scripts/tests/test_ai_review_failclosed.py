"""H6 (2026-07-05 audit): the AI risk-review layer must FAIL CLOSED.

Previously: client-None auto-approved on quant score, exceptions auto-approved
the whole batch, and actions missing from a (possibly truncated) reviews array
defaulted to APPROVE — the veto layer silently vanished exactly when the AI
stack was failing.
"""
import sys
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

sys.path.insert(0, str(Path(__file__).parent.parent))

from ai_review import review_proposed_actions, _review_batch, ReviewDecision  # noqa: E402


def _action(ticker="AAPL"):
    return SimpleNamespace(
        ticker=ticker, action_type="BUY", shares=10, price=100.0,
        stop_loss=90.0, take_profit=120.0, quant_score=70.0,
        factor_scores={}, regime="BULL", reason="test", proposal_id=None,
    )


def test_no_client_rejects_everything():
    with patch("ai_review.get_ai_client", return_value=None):
        reviewed = review_proposed_actions([_action()], {})
    assert all(r.decision == ReviewDecision.VETO for r in reviewed)


def test_api_exception_rejects_batch():
    client = MagicMock()
    client.messages.create.side_effect = RuntimeError("api down")
    reviewed = _review_batch(client, [_action()], {})
    assert all(r.decision == ReviewDecision.VETO for r in reviewed)


def test_truncated_response_rejects_batch():
    """stop_reason=max_tokens means a partial reviews array — reject all."""
    client = MagicMock()
    resp = MagicMock()
    resp.content = [MagicMock(type="text", text='{"reviews": [{"ticker": "AAPL", "decision": "APPROVE"}]}')]
    resp.stop_reason = "max_tokens"
    client.messages.create.return_value = resp
    reviewed = _review_batch(client, [_action("AAPL"), _action("MSFT")], {})
    assert all(r.decision == ReviewDecision.VETO for r in reviewed), (
        "truncated review must fail closed for the WHOLE batch"
    )


def test_action_missing_from_reviews_is_rejected_not_approved():
    client = MagicMock()
    resp = MagicMock()
    resp.content = [MagicMock(type="text", text='{"reviews": [{"ticker": "AAPL", "decision": "APPROVE", "confidence": 0.9, "reasoning": "ok"}]}')]
    resp.stop_reason = "end_turn"
    client.messages.create.return_value = resp
    reviewed = _review_batch(client, [_action("AAPL"), _action("MSFT")], {})
    by_ticker = {r.original.ticker: r for r in reviewed}
    assert by_ticker["AAPL"].decision == ReviewDecision.APPROVE
    assert by_ticker["MSFT"].decision == ReviewDecision.VETO, (
        "unreviewed action defaulted to APPROVE — fail-open"
    )
