#!/usr/bin/env python3
"""The regime-shift alert must be judged on the DESK's benchmark, not the fleet default.

2026-07-24 (caught live by Greg): MAX's prompt carried a "[MEDIUM] Regime Shift
Possible: Benchmark is 0.4% above 50-day SMA" alert while the same prompt's macro
block correctly showed ^GSPC $7408.30 BELOW its 50d ($7471.79). Root cause:
`_check_regime_shift` called `get_regime_analysis()` with NO argument, so it fell
through to the global default benchmark ^RUT (Russell 2000, which genuinely was
0.4% above its own 50d) and printed the Russell's relationship into an S&P desk's
prompt. Same portfolio-blind-singleton class as the capital-preservation halt.
"""
import sys
from pathlib import Path
from unittest.mock import MagicMock, patch
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import early_warning as ew
from market_regime import MarketRegime


def test_regime_shift_alert_uses_desk_benchmark_not_global_default(monkeypatch):
    # This test checks benchmark propagation, not a production desk's books.
    state = SimpleNamespace(config={"benchmark_symbol": "^GSPC", "fallback_benchmark": "SPY"})
    monkeypatch.setattr(ew, "load_portfolio_state", lambda **kwargs: state)
    system = ew.EarlyWarningSystem(portfolio_id="max")  # max is a ^GSPC desk
    desk_benchmark = system.state.config.get("benchmark_symbol")
    assert desk_benchmark, "test desk must have a configured benchmark"

    captured = {}

    def fake_regime(benchmark_symbol=None, fallback_benchmark=None, **kwargs):
        captured["benchmark_symbol"] = benchmark_symbol
        m = MagicMock()
        m.current_price = 7408.30
        m.sma_50 = 7471.79
        m.sma_200 = 7002.37
        m.above_50 = False
        m.above_200 = True
        m.regime = MarketRegime.SIDEWAYS
        return m

    with patch.object(ew, "get_regime_analysis", side_effect=fake_regime):
        system._check_regime_shift()

    # The alert must have been computed on the desk's own benchmark, never the
    # no-argument global default.
    assert captured.get("benchmark_symbol") == desk_benchmark, (
        f"regime alert used {captured.get('benchmark_symbol')!r}, "
        f"expected the desk's {desk_benchmark!r}"
    )


def test_no_regime_analysis_call_is_left_argumentless_in_early_warning():
    """Static guard: no `get_regime_analysis()` with empty parens anywhere in the
    module — every call must thread a benchmark. Catches a future regression that
    reintroduces the fleet-default fall-through."""
    import ast

    src = (Path(__file__).resolve().parent.parent / "early_warning.py").read_text()
    tree = ast.parse(src)
    argless = []
    for node in ast.walk(tree):
        if (isinstance(node, ast.Call)
                and isinstance(node.func, ast.Name)
                and node.func.id == "get_regime_analysis"
                and not node.args and not node.keywords):
            argless.append(node.lineno)
    assert not argless, f"argumentless get_regime_analysis() at lines {argless}"
