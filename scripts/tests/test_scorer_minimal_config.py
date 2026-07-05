"""StockScorer must tolerate configs missing optional keys (benchmark_symbol etc.).

Regression guard for the 2026-07-05 incident: the integration fixture's template
portfolio (data/portfolios/microcap) was retired, silently degrading test configs
to {}, and stock_scorer's bracket access on config["benchmark_symbol"] turned
that into a KeyError that broke 13 tests. Every other consumer of the key uses
.get() with a fallback — the scorer must too.
"""
import sys
from pathlib import Path
from unittest.mock import patch

import pandas as pd

sys.path.insert(0, str(Path(__file__).parent.parent))

from stock_scorer import StockScorer  # noqa: E402


def _fake_bars(rows: int = 30) -> pd.DataFrame:
    idx = pd.date_range("2026-01-01", periods=rows, freq="B")
    return pd.DataFrame(
        {
            "Open": 10.0,
            "High": 10.5,
            "Low": 9.5,
            "Close": [10.0 + i * 0.1 for i in range(rows)],
            "Volume": 100_000,
        },
        index=idx,
    )


def test_relative_strength_survives_config_without_benchmark_symbol():
    """A config lacking benchmark_symbol must not raise — fall back to a default."""
    scorer = StockScorer(config={})  # minimal config: no benchmark_symbol key
    with patch.object(StockScorer, "_fetch_price_data", return_value=_fake_bars()):
        score = scorer.score_relative_strength(_fake_bars())
    assert isinstance(score, float)
    assert 0.0 <= score <= 100.0


def test_benchmark_fallback_symbol_is_used():
    """With no benchmark_symbol in config, the default (^RUT) is fetched first."""
    scorer = StockScorer(config={})
    fetched = []

    def _capture(symbol, period="1mo"):
        fetched.append(symbol)
        return _fake_bars()

    with patch.object(StockScorer, "_fetch_price_data", side_effect=_capture):
        scorer._get_benchmark_data()
    assert fetched, "benchmark fetch never attempted"
    assert fetched[0] == "^RUT"
