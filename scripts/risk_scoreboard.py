#!/usr/bin/env python3
"""
Risk Scoreboard for GScott.

Provides portfolio-level risk assessment with:
- Overall risk score (0-100, higher = safer)
- Component breakdown (concentration, drawdown, exposure, volatility, stop proximity)
- Human-readable narratives
- Recommended actions
"""

import math
from dataclasses import dataclass, field
from typing import List, Optional, Tuple
import pandas as pd
import numpy as np

from market_regime import MarketRegime, regime_enabled
from portfolio_state import load_portfolio_state


# ─── Risk Levels ───
RISK_LEVELS = [
    (80, 100, "LOW", "green"),
    (60, 79, "MODERATE", "yellow"),
    (40, 59, "ELEVATED", "orange"),
    (20, 39, "HIGH", "red"),
    (0, 19, "CRITICAL", "darkred"),
]


# Status of a component that could not be scored because its input is missing.
STATUS_NO_DATA = "NO_DATA"


@dataclass
class RiskComponent:
    """Individual risk component score.

    ``score`` is ``None`` (and ``available`` False, ``status`` NO_DATA) when the
    component's input is missing: a missing input is not a grade. ``reason``
    says what is missing. ``tickers`` names the positions behind a warning.
    """
    name: str
    score: Optional[float]  # 0-100 (100 = safest); None = not enough data
    weight: float
    value: float  # Raw value (e.g., 15% concentration)
    threshold_warning: float
    threshold_danger: float
    status: str  # OK, WARNING, DANGER, NO_DATA
    narrative: str
    available: bool = True
    reason: Optional[str] = None
    tickers: List[str] = field(default_factory=list)


@dataclass
class RiskScoreboard:
    """Portfolio-level risk assessment.

    ``overall_score`` is ``None`` (``risk_level`` "UNKNOWN") when fewer than
    ``MIN_SCORED_COMPONENTS`` components have data; ``unavailable_reason`` says why.
    Components without data are left out of the weighted average.
    """
    overall_score: Optional[float]  # 0-100 (100 = safest); None = not enough data
    risk_level: str  # LOW/MODERATE/ELEVATED/HIGH/CRITICAL/UNKNOWN
    risk_color: str  # Color for display
    components: List[RiskComponent] = field(default_factory=list)
    narrative: str = ""
    recommended_actions: List[str] = field(default_factory=list)
    unavailable_reason: Optional[str] = None


def _finite_positive(value) -> Optional[float]:
    """``float(value)`` when it is a finite number above zero, else None."""
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    return number if math.isfinite(number) and number > 0 else None


def history_days(n: int) -> str:
    """'1 day' / '3 days' of equity history (one snapshot per trading day)."""
    return f"{n} day" if n == 1 else f"{n} days"


def operative_stop(row) -> Tuple[Optional[float], str]:
    """The stop that actually fires for a position row, and which kind it is.

    The Book reads the persisted ``effective_stop`` (RiskLayer's recommended
    stop = max of fixed, trailing, volatility and regime stops, written at
    book-update time; see ``schema.POSITION_COLUMNS``). ``stop_loss`` is only
    the fixed component. Falls back to ``stop_loss`` when ``effective_stop`` was
    never computed (blank), the same rule as the dashboard's ``stopDistance``.
    """
    effective = _finite_positive(row.get("effective_stop"))
    if effective is not None:
        kind = str(row.get("effective_stop_type") or "").strip()
        return effective, (kind if kind and kind.lower() != "nan" else "operative")
    fixed = _finite_positive(row.get("stop_loss"))
    if fixed is not None:
        return fixed, "fixed"
    return None, ""


def stop_distance_pct(row) -> Optional[float]:
    """% the price sits above the operative stop (negative = through it).

    Same definition as the dashboard Book (``stopDistance`` in
    ``control-room/lib/derive.ts``): ``(price - stop) / price * 100``.
    None when the row has no usable price or stop.
    """
    price = _finite_positive(row.get("current_price"))
    stop, _ = operative_stop(row)
    if price is None or stop is None:
        return None
    return (price - stop) / price * 100.0


class RiskScoreboardCalculator:
    """Calculate portfolio risk scoreboard."""

    # Component weights
    WEIGHTS = {
        "concentration": 0.25,
        "drawdown": 0.25,
        "exposure": 0.20,
        "volatility": 0.15,
        "stop_proximity": 0.15,
    }

    # Thresholds for each component
    THRESHOLDS = {
        "concentration": {"warning": 20.0, "danger": 35.0},  # % in single position
        "drawdown": {"warning": 8.0, "danger": 15.0},  # % from peak
        "exposure": {"warning": 85.0, "danger": 95.0},  # % invested
        "volatility": {"warning": 25.0, "danger": 40.0},  # annualized vol %
        "stop_proximity": {"warning": 3.0, "danger": 2.0},  # % from stop
    }

    # Optimal exposure by regime
    REGIME_OPTIMAL_EXPOSURE = {
        MarketRegime.BULL: 80.0,
        MarketRegime.SIDEWAYS: 60.0,
        MarketRegime.BEAR: 30.0,
    }

    # History needed before a history-based component may be graded.
    MIN_SNAPSHOTS_DRAWDOWN = 2
    MIN_SNAPSHOTS_VOLATILITY = 5

    # Fewer scored components than this and the overall score is None: a score
    # built from facts that hold for any new desk (no positions, no stops) is not
    # a risk assessment.
    MIN_SCORED_COMPONENTS = 4

    # Score bands a status must agree with (score >= OK_MIN is "OK").
    SCORE_OK_MIN = 60.0
    SCORE_WARNING_MIN = 30.0
    # Stop proximity can never score as comfortable while a position is inside
    # the warning (<= 79) or danger (<= 59) distance.
    STOP_SCORE_CAP_NEAR = 79.0
    STOP_SCORE_CAP_VERY_NEAR = 59.0

    def __init__(self, portfolio_id: str = None):
        self.state = load_portfolio_state(fetch_prices=False, portfolio_id=portfolio_id)

    def calculate(self) -> RiskScoreboard:
        """Calculate full risk scoreboard."""
        positions_df = self.state.positions
        snapshots_df = self.state.snapshots
        regime = self.state.regime
        config = getattr(self.state, "config", None) or {}

        components = [
            self._calc_concentration(positions_df),
            self._calc_drawdown(snapshots_df),
            self._calc_exposure(positions_df, snapshots_df, regime, config),
            self._calc_volatility(snapshots_df),
            self._calc_stop_proximity(positions_df),
        ]

        overall_score, unavailable_reason = self._overall_score(components)
        if overall_score is None:
            risk_level, risk_color = "UNKNOWN", "gray"
        else:
            risk_level, risk_color = self._get_risk_level(overall_score)

        return RiskScoreboard(
            overall_score=overall_score,
            risk_level=risk_level,
            risk_color=risk_color,
            components=components,
            narrative=self._generate_narrative(components, regime, unavailable_reason),
            recommended_actions=self._generate_recommendations(components, regime, unavailable_reason),
            unavailable_reason=unavailable_reason,
        )

    # ─── helpers ───

    def _no_data(self, key: str, name: str, reason: str) -> RiskComponent:
        """A component whose input is missing: no score, no status claim."""
        return RiskComponent(
            name=name,
            score=None,
            weight=self.WEIGHTS[key],
            value=0.0,
            threshold_warning=self.THRESHOLDS[key]["warning"],
            threshold_danger=self.THRESHOLDS[key]["danger"],
            status=STATUS_NO_DATA,
            narrative=f"Not scored: {reason}",
            available=False,
            reason=reason,
        )

    def _overall_score(self, components: List[RiskComponent]) -> Tuple[Optional[float], Optional[str]]:
        """Weighted average over the components that have data (weights renormalised)."""
        scored = [c for c in components if c.available and c.score is not None]
        if len(scored) < self.MIN_SCORED_COMPONENTS:
            missing = [f"{c.name}: {c.reason}." for c in components if not c.available]
            reason = (
                f"Scored once {self.MIN_SCORED_COMPONENTS} of the {len(components)} measures "
                f"have data; {len(scored)} do so far."
            )
            if missing:
                reason += " " + " ".join(missing)
            return None, reason
        total_weight = sum(c.weight for c in scored)
        return round(sum(c.score * c.weight for c in scored) / total_weight, 1), None

    def _status_from_score(self, score: float) -> str:
        if score >= self.SCORE_OK_MIN:
            return "OK"
        if score >= self.SCORE_WARNING_MIN:
            return "WARNING"
        return "DANGER"

    # ─── components ───

    def _calc_concentration(self, positions_df: pd.DataFrame) -> RiskComponent:
        """Calculate concentration risk (largest position as a % of money invested,
        cash excluded: the Book shows the same position as a % of the whole desk)."""
        if positions_df.empty or "market_value" not in positions_df.columns:
            # No open positions is a fact (nothing to be concentrated in), not a gap.
            return RiskComponent(
                name="Concentration",
                score=100.0,
                weight=self.WEIGHTS["concentration"],
                value=0.0,
                threshold_warning=self.THRESHOLDS["concentration"]["warning"],
                threshold_danger=self.THRESHOLDS["concentration"]["danger"],
                status="OK",
                narrative="No positions - no concentration risk",
            )

        total_value = positions_df["market_value"].sum()
        largest_ticker = ""
        if total_value == 0:
            max_pct = 0.0
        else:
            max_value = positions_df["market_value"].max()
            max_pct = (max_value / total_value) * 100
            largest_ticker = positions_df.loc[positions_df["market_value"].idxmax(), "ticker"]

        # Score: 0% concentration = 100, 40%+ = 0
        score = max(0, 100 - (max_pct * 2.5))

        # Status
        if max_pct >= self.THRESHOLDS["concentration"]["danger"]:
            status = "DANGER"
            narrative = f"High concentration: {largest_ticker} is {max_pct:.1f}% of invested"
        elif max_pct >= self.THRESHOLDS["concentration"]["warning"]:
            status = "WARNING"
            narrative = f"Elevated concentration: {largest_ticker} is {max_pct:.1f}% of invested"
        else:
            status = "OK"
            narrative = f"Concentration OK: largest position is {max_pct:.1f}% of invested"

        return RiskComponent(
            name="Concentration",
            score=round(score, 1),
            weight=self.WEIGHTS["concentration"],
            value=round(max_pct, 1),
            threshold_warning=self.THRESHOLDS["concentration"]["warning"],
            threshold_danger=self.THRESHOLDS["concentration"]["danger"],
            status=status,
            narrative=narrative,
            tickers=[str(largest_ticker)] if largest_ticker and status != "OK" else [],
        )

    def _calc_drawdown(self, snapshots_df: pd.DataFrame) -> RiskComponent:
        """Calculate drawdown risk (current % from peak)."""
        if snapshots_df.empty or "total_equity" not in snapshots_df.columns:
            return self._no_data("drawdown", "Drawdown", "no equity history yet")
        equity = pd.to_numeric(snapshots_df["total_equity"], errors="coerce").dropna()
        if len(equity) < self.MIN_SNAPSHOTS_DRAWDOWN:
            return self._no_data(
                "drawdown", "Drawdown",
                f"{history_days(len(equity))} of history so far; a drawdown needs {self.MIN_SNAPSHOTS_DRAWDOWN}",
            )

        peak = equity.max()
        current = equity.iloc[-1]

        if peak == 0:
            drawdown_pct = 0.0
        else:
            drawdown_pct = ((peak - current) / peak) * 100

        # Score: 0% drawdown = 100, 20%+ = 0
        score = max(0, 100 - (drawdown_pct * 5))

        # Status
        if drawdown_pct >= self.THRESHOLDS["drawdown"]["danger"]:
            status = "DANGER"
            narrative = f"Significant drawdown: {drawdown_pct:.1f}% below peak (${peak:,.0f})"
        elif drawdown_pct >= self.THRESHOLDS["drawdown"]["warning"]:
            status = "WARNING"
            narrative = f"Moderate drawdown: {drawdown_pct:.1f}% below peak"
        else:
            status = "OK"
            narrative = f"Drawdown minimal: {drawdown_pct:.1f}% from peak"

        return RiskComponent(
            name="Drawdown",
            score=round(score, 1),
            weight=self.WEIGHTS["drawdown"],
            value=round(drawdown_pct, 1),
            threshold_warning=self.THRESHOLDS["drawdown"]["warning"],
            threshold_danger=self.THRESHOLDS["drawdown"]["danger"],
            status=status,
            narrative=narrative,
        )

    def _calc_exposure(
        self,
        positions_df: pd.DataFrame,
        snapshots_df: pd.DataFrame,
        regime: MarketRegime,
        config: Optional[dict] = None,
    ) -> RiskComponent:
        """Calculate exposure risk (% invested).

        Market Regime ON: graded against the regime's optimal exposure.
        Market Regime OFF (``regime.enabled: false``): the desk has told the
        system the regime does not govern it, so grading it against a regime
        optimum would punish it for a rule it does not follow. It is graded
        against the desk's own configured invested ceiling (``max_invested_pct``,
        100 when unset) instead: the same 85% / 95% warning / danger thresholds,
        applied to the share of that ceiling in use.
        """
        if snapshots_df.empty or "total_equity" not in snapshots_df.columns:
            return self._no_data("exposure", "Exposure", "no equity history yet")

        total_equity = snapshots_df["total_equity"].iloc[-1]
        if pd.isna(total_equity) or total_equity <= 0:
            return self._no_data("exposure", "Exposure", "latest equity is zero or missing")
        if positions_df.empty or "market_value" not in positions_df.columns:
            positions_value = 0.0
        else:
            positions_value = positions_df["market_value"].sum()

        exposure_pct = (positions_value / total_equity) * 100
        thresholds = self.THRESHOLDS["exposure"]

        if not regime_enabled(config):
            ceiling = _finite_positive((config or {}).get("max_invested_pct")) or 100.0
            ceiling = min(ceiling, 100.0)
            utilisation = exposure_pct / ceiling * 100
            score = max(0.0, min(100.0, 100 - max(0.0, utilisation - 70.0) * 2))
            # "(68% of the 100% ceiling)" only repeats the number; say it when it differs.
            share = f" ({utilisation:.0f}% of the {ceiling:.0f}% ceiling)" if ceiling < 100 else ""
            basis = (
                f"Market Regime is off for this desk, so exposure is judged against its own "
                f"{ceiling:.0f}% invested ceiling, not a regime target."
            )
            if utilisation >= thresholds["danger"]:
                status = "DANGER"
                label = f"Very high exposure: {exposure_pct:.0f}% invested{share}"
            elif utilisation >= thresholds["warning"]:
                status = "WARNING"
                label = f"High exposure: {exposure_pct:.0f}% invested{share}"
            else:
                status = "OK"
                label = f"Exposure OK: {exposure_pct:.0f}% invested{share}"
            narrative = f"{label}. {basis}"
        else:
            optimal = self.REGIME_OPTIMAL_EXPOSURE.get(regime, 60.0)
            deviation = exposure_pct - optimal
            if deviation > 0:  # Over-exposed: penalty rises with regime risk
                if regime == MarketRegime.BEAR:
                    penalty_multiplier = 3.0
                elif regime == MarketRegime.SIDEWAYS:
                    penalty_multiplier = 2.0
                else:
                    penalty_multiplier = 1.0
                score = max(0, 100 - (deviation * penalty_multiplier))
            else:  # Under-exposed (less risky, but opportunity cost)
                score = max(0, 100 - (abs(deviation) * 0.5))

            # The status is the worse of the absolute-exposure status and the
            # score's own band, so the words can never read "OK" beside a failing
            # score.
            absolute = (
                "DANGER" if exposure_pct >= thresholds["danger"]
                else "WARNING" if exposure_pct >= thresholds["warning"]
                else "OK"
            )
            order = {"OK": 0, "WARNING": 1, "DANGER": 2}
            from_score = self._status_from_score(score)
            status = absolute if order[absolute] >= order[from_score] else from_score
            where = f"{exposure_pct:.0f}% invested vs {optimal:.0f}% optimal for {regime.value}"
            if status == "OK":
                narrative = f"Exposure OK: {where}"
            else:
                narrative = (
                    f"{'Very high' if status == 'DANGER' else 'High'} exposure: {where} "
                    f"({abs(deviation):.0f} points {'over' if deviation > 0 else 'under'})"
                )

        return RiskComponent(
            name="Exposure",
            score=round(score, 1),
            weight=self.WEIGHTS["exposure"],
            value=round(exposure_pct, 1),
            threshold_warning=thresholds["warning"],
            threshold_danger=thresholds["danger"],
            status=status,
            narrative=narrative,
        )

    def _calc_volatility(self, snapshots_df: pd.DataFrame) -> RiskComponent:
        """Calculate portfolio volatility risk."""
        if snapshots_df.empty or "total_equity" not in snapshots_df.columns:
            return self._no_data("volatility", "Volatility", "no equity history yet")
        if len(snapshots_df) < self.MIN_SNAPSHOTS_VOLATILITY:
            return self._no_data(
                "volatility", "Volatility",
                f"{history_days(len(snapshots_df))} of history so far; volatility needs {self.MIN_SNAPSHOTS_VOLATILITY}",
            )

        # Calculate daily returns
        equity = snapshots_df["total_equity"]
        returns = equity.ffill().pct_change().dropna()

        if len(returns) < 2:
            return self._no_data("volatility", "Volatility", "fewer than 2 daily returns")

        # Annualized volatility
        daily_vol = returns.std()
        annual_vol = daily_vol * np.sqrt(252) * 100

        # Score: 0% vol = 100, 50%+ = 0
        score = max(0, 100 - (annual_vol * 2))

        # Status
        if annual_vol >= self.THRESHOLDS["volatility"]["danger"]:
            status = "DANGER"
            narrative = f"High portfolio volatility: {annual_vol:.1f}% annualized"
        elif annual_vol >= self.THRESHOLDS["volatility"]["warning"]:
            status = "WARNING"
            narrative = f"Elevated volatility: {annual_vol:.1f}% annualized"
        else:
            status = "OK"
            narrative = f"Volatility acceptable: {annual_vol:.1f}% annualized"

        return RiskComponent(
            name="Volatility",
            score=round(score, 1),
            weight=self.WEIGHTS["volatility"],
            value=round(annual_vol, 1),
            threshold_warning=self.THRESHOLDS["volatility"]["warning"],
            threshold_danger=self.THRESHOLDS["volatility"]["danger"],
            status=status,
            narrative=narrative,
        )

    def _calc_stop_proximity(self, positions_df: pd.DataFrame) -> RiskComponent:
        """How many positions sit near the stop that actually fires.

        Distance is to the operative stop (``operative_stop``: the persisted
        ``effective_stop``, trailing stops included), not the fixed ``stop_loss``
        column, and uses the same definition as the Book.
        """
        warn = self.THRESHOLDS["stop_proximity"]["warning"]
        danger = self.THRESHOLDS["stop_proximity"]["danger"]

        if positions_df.empty:
            # Nothing held is a fact (no stop can be hit), not a gap.
            return RiskComponent(
                name="Stop Proximity",
                score=100.0,
                weight=self.WEIGHTS["stop_proximity"],
                value=0.0,
                threshold_warning=warn,
                threshold_danger=danger,
                status="OK",
                narrative="No open positions - no stops to hit",
            )

        rows = []  # (ticker, distance %, stop kind)
        for _, row in positions_df.iterrows():
            distance = stop_distance_pct(row)
            if distance is None:
                continue
            _, kind = operative_stop(row)
            rows.append((str(row.get("ticker", "")), distance, kind))

        if not rows:
            return self._no_data(
                "stop_proximity", "Stop Proximity",
                f"none of the {len(positions_df)} open position(s) has a usable stop and price",
            )

        near = sorted((r for r in rows if r[1] <= warn), key=lambda r: r[1])
        very_near = [r for r in near if r[1] <= danger]
        pct_near = len(near) / len(rows) * 100
        pct_very_near = len(very_near) / len(rows) * 100

        # Score: share of positions near their stop, counting the very near twice.
        score = max(0.0, 100 - pct_near * 1.5 - pct_very_near * 1.5)
        if very_near:
            score = min(score, self.STOP_SCORE_CAP_VERY_NEAR)
        elif near:
            score = min(score, self.STOP_SCORE_CAP_NEAR)

        def fmt(item) -> str:
            ticker, distance, kind = item
            suffix = f", {kind} stop" if kind and kind not in ("fixed", "operative") else ""
            return f"{ticker} {distance:.1f}%{suffix}"

        skipped = len(positions_df) - len(rows)
        skipped_note = f" ({skipped} position(s) without a usable stop not counted)" if skipped else ""

        if very_near:
            status = "DANGER"
            narrative = (
                f"{len(very_near)} position(s) within {danger:g}% of their stop: "
                f"{', '.join(fmt(r) for r in very_near)}"
            )
            others = [r for r in near if r not in very_near]
            if others:
                narrative += f"; also within {warn:g}%: {', '.join(fmt(r) for r in others)}"
        elif near:
            status = "WARNING"
            narrative = (
                f"{len(near)} position(s) within {warn:g}% of their stop: "
                f"{', '.join(fmt(r) for r in near)}"
            )
        else:
            status = "OK"
            nearest = min(rows, key=lambda r: r[1])
            narrative = (
                f"No position is within {warn:g}% of its stop "
                f"(nearest: {nearest[0]} at {nearest[1]:.1f}%)"
            )
        narrative += skipped_note

        return RiskComponent(
            name="Stop Proximity",
            score=round(score, 1),
            weight=self.WEIGHTS["stop_proximity"],
            value=round(pct_near, 1),
            threshold_warning=warn,
            threshold_danger=danger,
            status=status,
            narrative=narrative,
            tickers=[r[0] for r in near],
        )

    def _get_risk_level(self, score: float) -> tuple:
        """Get risk level and color from score."""
        # Bands are listed high to low and matched on their lower bound, so a
        # fractional score between two whole-number bands (59.4) lands in the band
        # below it (ELEVATED), never falls through to the worst level.
        for low, _high, level, color in RISK_LEVELS:
            if score >= low:
                return level, color
        return "CRITICAL", "darkred"

    def _generate_narrative(
        self, components: List[RiskComponent], regime: MarketRegime, unavailable_reason: Optional[str] = None
    ) -> str:
        """Generate overall risk narrative, derived from the components."""
        if unavailable_reason:
            return f"Risk not scored yet. {unavailable_reason}"
        danger_components = [c for c in components if c.status == "DANGER"]
        warning_components = [c for c in components if c.status == "WARNING"]
        no_data = [c for c in components if not c.available]

        if danger_components:
            worst = danger_components[0]
            text = f"Portfolio risk elevated due to {worst.name.lower()}. {worst.narrative}"
            more = [c.name.lower() for c in danger_components[1:] + warning_components]
            if more:
                text += f" Also flagged: {', '.join(more)}."
        elif warning_components:
            worst = warning_components[0]
            text = f"Minor concerns with {worst.name.lower()}. {worst.narrative}"
            more = [c.name.lower() for c in warning_components[1:]]
            if more:
                text += f" Also flagged: {', '.join(more)}."
        else:
            text = f"Portfolio risk well-managed for current {regime.value} market conditions."
        if no_data:
            text += " Not scored (no data): " + ", ".join(c.name.lower() for c in no_data) + "."
        return text

    def _generate_recommendations(
        self, components: List[RiskComponent], regime: MarketRegime, unavailable_reason: Optional[str] = None
    ) -> List[str]:
        """Generate actionable recommendations."""
        recommendations = []

        for component in components:
            if component.status == "DANGER":
                if component.name == "Concentration":
                    recommendations.append("Consider trimming largest position to reduce concentration risk")
                elif component.name == "Drawdown":
                    recommendations.append("Review all positions for potential exits to stop the bleeding")
                elif component.name == "Exposure":
                    recommendations.append(f"Reduce exposure to match {regime.value} market conditions")
                elif component.name == "Volatility":
                    recommendations.append("Consider rotating into lower-volatility positions")
                elif component.name == "Stop Proximity":
                    recommendations.append(
                        f"Prepare for potential stop-loss executions: {', '.join(component.tickers)}"
                    )
            elif component.status == "WARNING":
                if component.name == "Concentration":
                    recommendations.append("Monitor largest position for potential trimming")
                elif component.name == "Drawdown":
                    recommendations.append("Tighten stops on underperforming positions")
                elif component.name == "Exposure":
                    recommendations.append("Consider holding more cash given market conditions")
                elif component.name == "Stop Proximity":
                    recommendations.append(f"Watch positions near their stop: {', '.join(component.tickers)}")
                elif component.name == "Volatility":
                    recommendations.append("Watch portfolio volatility; consider lower-volatility positions")

        if unavailable_reason:
            recommendations.append("Not enough history to score risk yet; it is scored as daily history builds up")
        elif not recommendations:
            if any(not c.available for c in components):
                recommendations.append("No risk actions flagged by the components that have data")
            else:
                recommendations.append("Portfolio risk is well-managed - maintain current strategy")

        return recommendations


def get_risk_scoreboard(portfolio_id: str = None) -> RiskScoreboard:
    """Get current risk scoreboard."""
    calculator = RiskScoreboardCalculator(portfolio_id=portfolio_id)
    return calculator.calculate()


# ─── CLI for Testing ───
if __name__ == "__main__":
    print("\n─── Risk Scoreboard ───\n")

    scoreboard = get_risk_scoreboard()

    if scoreboard.overall_score is None:
        print(f"Overall Risk Score: not scored ({scoreboard.unavailable_reason})")
    else:
        print(f"Overall Risk Score: {scoreboard.overall_score}/100 ({scoreboard.risk_level})")
    print()

    print("Components:")
    for c in scoreboard.components:
        status_icon = "✓" if c.status == "OK" else ("⚠" if c.status == "WARNING" else ("✗" if c.status == "DANGER" else "?"))
        score_text = "n/a" if c.score is None else f"{c.score:.0f}/100"
        print(f"  {status_icon} {c.name}: {score_text} (value: {c.value:.1f})")

    print()
    print(f"Narrative: {scoreboard.narrative}")

    print()
    print("Recommendations:")
    for rec in scoreboard.recommended_actions:
        print(f"  - {rec}")
