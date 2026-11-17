#!/usr/bin/env python3
"""Desk-config keys that nothing in MCR reads.

A desk ``config.json`` carries many settings that look like controls but have no
effect on trading: some were never wired up, some belonged to the old rule-based
layers that were removed in review phase 4. This module is the single list of
them. It is deliberately a *denylist* of keys measured as unread, not an
allowlist of known keys: an unknown key is never reported as ignored, so a
setting that is read through some path this list does not know about can never
be mislabelled.

Nothing here refuses a config. The loader only *reports* these keys
(``note_ignored_keys``); ``strip_ignored_keys`` is used by new-desk creation and
by ``mcr config prune``.

Kept on purpose, so never listed here:
- record-keeping: ``birth.*``, ``strategy.*``, ``dna_derivation.*``, ``created_at``;
- labels the validator checks: ``risk_per_trade_basis``, ``max_loss_at_stop_source``,
  ``learning.cross_dna_transfer``, ``constraint_enforcement.evidence_mode``;
- the sector and top-3 limit keys (``enhanced_trading.layer3.sector_limit_pct``,
  ``top3_limit_pct``) and their ``constraint_enforcement`` switches: review
  phase 6 makes them switchable per desk.
- the market-regime switches ``regime.enabled``, ``regime.pm_view`` and
  ``regime.stop_mode`` (validated in ``portfolio_config``; read by
  ``market_regime``), and ``enhanced_trading.layer1.regime_stops``, which the
  flat regime stop still reads (its SIDEWAYS value).

A path segment ``*`` matches every key at that level. Re-measure with
``scripts/tests/test_config_keys.py`` before adding or removing an entry.
"""

from __future__ import annotations

import logging
from copy import deepcopy
from typing import Any, Iterator, Mapping

log = logging.getLogger(__name__)

NEVER_READ = "never read by any code"
OLD_LAYER = "used only by the removed rule-based layers"
CORRELATION = "correlation limit: not offered (Greg, 2026-11-02)"

# (dotted path, why it is ignored). A path is either a single setting or a whole
# block; a block is reported as one entry with its setting count.
IGNORED_KEYS: tuple[tuple[str, str], ...] = (
    ("chart_days", NEVER_READ),
    ("initial_deployment_target_pct", OLD_LAYER),
    ("data_provider", NEVER_READ),
    ("discovery.enabled", NEVER_READ),
    ("discovery.run_frequency", NEVER_READ),
    ("discovery.watchlist.core_tickers_file", NEVER_READ),
    ("discovery.watchlist.remove_poor_performers", NEVER_READ),
    ("discovery.watchlist.min_trades_for_removal", NEVER_READ),
    ("discovery.watchlist.max_loss_rate_for_removal", NEVER_READ),
    ("universe.refresh_frequency_days", NEVER_READ),
    ("universe.tiers.core.scan_frequency", NEVER_READ),
    ("universe.sources.curated.file", NEVER_READ),
    ("scoring.momentum.acceleration_bonus", NEVER_READ),
    ("scoring.momentum.timeframes.*.days", NEVER_READ),
    ("scoring.rsi.enabled", NEVER_READ),
    ("scoring.rsi.thresholds", NEVER_READ),
    ("scoring.fallback_weights", NEVER_READ),
    ("risk_management.capital_preservation.triggers.regime_bear_auto_enable", NEVER_READ),
    ("learning.review_period_trades", NEVER_READ),
    ("learning.confidence_min", OLD_LAYER),
    ("learning.confidence_max", OLD_LAYER),
    ("learning.confidence_multiplier_enabled", OLD_LAYER),
    ("learning.fast_pattern_learning", NEVER_READ),
    ("learning.conviction_calibration", NEVER_READ),
    ("learning.stop_optimization", NEVER_READ),
    ("learning.auto_tuning", NEVER_READ),
    ("enhanced_trading.enable_layers", NEVER_READ),
    ("enhanced_trading.layer1.aggressiveness", NEVER_READ),
    ("enhanced_trading.layer2", OLD_LAYER),
    ("enhanced_trading.layer3.enable_composition", OLD_LAYER),
    ("enhanced_trading.layer3.enable_rebalancing", OLD_LAYER),
    ("enhanced_trading.layer3.rebalance_trigger_pct", OLD_LAYER),
    ("enhanced_trading.layer3.rebalance_target_pct", OLD_LAYER),
    ("enhanced_trading.layer3.correlation_threshold", CORRELATION),
    ("enhanced_trading.layer3.correlation_lookback_days", CORRELATION),
    ("enhanced_trading.layer3.max_correlated_positions", CORRELATION),
    ("enhanced_trading.layer4", OLD_LAYER),
    ("enhanced_trading.rotation", OLD_LAYER),
    ("enhanced_trading.reentry_guard.stop_loss_cooldown_days", NEVER_READ),
    ("constraint_enforcement.max_correlated_positions", CORRELATION),
    ("exit_review.continue_winners_with_fresh_evidence", NEVER_READ),
)


def _match(node: Any, parts: tuple[str, ...], prefix: tuple[str, ...]) -> Iterator[tuple[str, ...]]:
    """Yield the concrete key paths in ``node`` that match ``parts``."""
    if not parts:
        yield prefix
        return
    if not isinstance(node, Mapping):
        return
    head, rest = parts[0], parts[1:]
    keys = list(node) if head == "*" else ([head] if head in node else [])
    for key in keys:
        yield from _match(node[key], rest, prefix + (key,))


def _leaf_count(node: Any) -> int:
    if isinstance(node, Mapping) and node:
        return sum(_leaf_count(v) for v in node.values())
    return 1


def find_ignored_keys(config: Mapping[str, Any]) -> list[dict[str, Any]]:
    """Return ``[{path, settings, why}]`` for every ignored key present in ``config``."""
    found: list[dict[str, Any]] = []
    for pattern, why in IGNORED_KEYS:
        for parts in _match(config, tuple(pattern.split(".")), ()):
            node: Any = config
            for part in parts:
                node = node[part]
            found.append({"path": ".".join(parts), "settings": _leaf_count(node), "why": why})
    return found


def strip_ignored_keys(config: Mapping[str, Any]) -> dict[str, Any]:
    """Return a deep copy of ``config`` without the ignored keys.

    Only the listed keys are removed; a parent block that ends up empty stays,
    so nothing but ignored keys ever disappears.
    """
    out = deepcopy(dict(config))
    for pattern, _why in IGNORED_KEYS:
        for parts in list(_match(out, tuple(pattern.split(".")), ())):
            parent: Any = out
            for part in parts[:-1]:
                parent = parent[part]
            parent.pop(parts[-1], None)
    return out


_NOTED: set[tuple[str, tuple[str, ...]]] = set()


def note_ignored_keys(desk_id: str | None, config: Mapping[str, Any]) -> list[dict[str, Any]]:
    """Log, once per process and desk, which keys of a loaded config are ignored.

    Reporting only: this never raises on account of the config's content, and a
    reporting failure is logged and swallowed so it can never stop a load.
    """
    try:
        found = find_ignored_keys(config)
        if found:
            signature = (desk_id or "", tuple(item["path"] for item in found))
            if signature not in _NOTED:
                _NOTED.add(signature)
                total = sum(item["settings"] for item in found)
                log.info(
                    "config %s: %d setting(s) in %d block(s) are ignored (nothing reads them): %s. "
                    "See `mcr config ignored`.",
                    desk_id or "<global>", total, len(found),
                    ", ".join(item["path"] for item in found[:6])
                    + (" ..." if len(found) > 6 else ""),
                )
        return found
    except Exception:  # noqa: BLE001 - reporting must never break a config load
        log.warning("could not check %s for ignored keys", desk_id or "<global>", exc_info=True)
        return []
