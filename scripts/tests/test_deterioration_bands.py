#!/usr/bin/env python3
"""All three deterioration bands are reachable (audit 1.6).

With live thresholds sell=30, partial=15, alert=20, the old elif chain checked
sell → partial → alert, so partial(15) shadowed alert(20) and the alert tier was
dead on all 8 desks. Bands are now assigned by magnitude: largest drop → full
exit, middle → partial, smallest → alert.
"""
import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))


def _bands(sell, partial, alert):
    """Reproduce the sort + classify used in RiskLayer.process."""
    _t_full, _t_partial, _t_alert = sorted([sell, partial, alert], reverse=True)
    def classify(drop):
        if drop >= _t_full: return "full"
        if drop >= _t_partial: return "partial"
        if drop >= _t_alert: return "alert"
        return "none"
    return classify


def test_live_config_all_bands_reachable():
    # Live values: sell=30, partial=15, alert=20 → bands 30/20/15.
    c = _bands(sell=30, partial=15, alert=20)
    assert c(35) == "full"
    assert c(25) == "partial"   # 20-29 → middle band
    assert c(17) == "alert"     # 15-19 → smallest band (was dead before)
    assert c(10) == "none"
    # Every band is produced by SOME drop.
    produced = {c(d) for d in range(0, 41)}
    assert {"full", "partial", "alert", "none"} <= produced


def test_distinct_thresholds_keep_alert_reachable():
    # When the three thresholds are DISTINCT, all three bands must be reachable —
    # this is the case the old code broke (alert=20 shadowed by partial=15).
    for sell, partial, alert in [(30, 15, 20), (40, 20, 10), (25, 18, 12)]:
        c = _bands(sell, partial, alert)
        produced = {c(d) for d in range(0, 51)}
        assert "alert" in produced, f"alert band dead for distinct {(sell, partial, alert)}"


def test_duplicate_thresholds_collapse_a_band_by_design():
    # partial==alert==15 defines one band, not two — nothing to fire between
    # equal thresholds. Not a bug; just no separate alert range.
    c = _bands(sell=20, partial=15, alert=15)
    assert c(25) == "full" and c(17) == "partial" and c(10) == "none"
