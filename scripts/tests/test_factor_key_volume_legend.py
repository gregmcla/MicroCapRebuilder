"""The PM's factor key must describe volm as relative volume, never liquidity.

stock_scorer.score_volume is the last-5-day over last-20-day volume ratio
(50 = normal, 100 = double), so a thinly traded name can score 100.
"""
from scripts import ai_allocator


def test_compact_key_describes_relative_volume_not_liquidity():
    key = ai_allocator._FACTOR_KEY_COMPACT
    assert "RELATIVE VOLUME" in key
    assert "NOT liquidity" in key
    assert "more liquid" not in key
    assert "volm is liquidity" not in key


def test_full_key_carries_the_same_volume_rule():
    assert ai_allocator._VOLM_RULE in ai_allocator._FACTOR_KEY_FULL
