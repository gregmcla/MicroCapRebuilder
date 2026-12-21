// A score the source could not compute is not a grade: every pane keeps the rest of the payload, shows the
// reason in words, and prints no 0, no empty bar and no bare "Unavailable".
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import type { ReactElement } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { beforeEach, describe, expect, it, vi } from "vitest";
import type { IntelligenceBriefData } from "../../../lib/types";
import SnapshotView from "../../intelligence/SnapshotView";
import { RiskSection } from "../../portfolio/position-inspector/PositionInspector";
import HealthTab from "../../world/sections/HealthTab";
import { actionableRecommendations, componentUnavailable, pivotLabel, riskLevelLabel } from "../healthScores";

const done = (data: unknown) => ({ data, isLoading: false, isError: false, error: null, refetch: () => {} });
let override: Record<string, unknown> = {};

vi.mock("../hooks", async (importOriginal) => {
  const real = await importOriginal<typeof import("../hooks")>();
  const out: Record<string, unknown> = { ...real };
  for (const key of Object.keys(real)) {
    if (key.startsWith("use")) out[key] = () => (key in override ? override[key] : done(undefined));
  }
  return out;
});

const html = (node: ReactElement) =>
  renderToStaticMarkup(<QueryClientProvider client={new QueryClient()}>{node}</QueryClientProvider>);
const text = (s: string) => s.replace(/<[^>]+>/g, " ").replace(/\s+/g, " ").trim();

const STOP_NARRATIVE = "2 positions within 5% of their stop: ABC, XYZ";
const RISK_REASON = "Only 3 of 5 risk components have data (need 4): missing Drawdown (1 equity snapshot(s); need 2 to measure a drawdown)";

function brief(): IntelligenceBriefData {
  return {
    health: {
      score: null,
      grade: null,
      grade_description: "Not enough data to grade this strategy yet",
      components: [
        { name: "Performance", score: null, weight: 0.3, grade: null, details: {}, issues: [], strengths: [], available: false, reason: "3 day(s) tracked; need 5" },
        { name: "Risk Control", score: 82.4, weight: 0.2, grade: "B+", details: {}, issues: [], strengths: [], available: true },
      ],
      diagnosis: "Not enough data to grade this strategy yet. Only 1 of 4 components have data.",
      what_working: [],
      what_struggling: [],
      recommendations: ["Not enough history to grade the strategy; revisit as results accumulate"],
      pivot_recommended: false,
      pivot_urgency: "unknown",
      unavailable_reason: "Only 1 of 4 components have data and Performance is not one of them (need 3, including Performance)",
    },
    metrics: null,
    factor_summary: [],
    weight_suggestions: [],
    factor_deltas: {},
    risk: {
      overall_score: null,
      risk_level: "UNKNOWN",
      risk_color: "gray",
      components: [
        { name: "Concentration", score: 91, weight: 0.25, value: 9, threshold_warning: 15, threshold_danger: 25, status: "OK", narrative: "Concentration OK", available: true },
        { name: "Drawdown", score: null, weight: 0.2, value: 0, threshold_warning: 10, threshold_danger: 20, status: "NO_DATA", narrative: "Not scored: 1 equity snapshot(s); need 2 to measure a drawdown", available: false, reason: "1 equity snapshot(s); need 2 to measure a drawdown" },
        { name: "Stop Proximity", score: 40, weight: 0.15, value: 2, threshold_warning: 1, threshold_danger: 3, status: "WARNING", narrative: STOP_NARRATIVE, available: true, tickers: ["ABC", "XYZ"] },
      ],
      narrative: `Risk not scored: ${RISK_REASON}.`,
      recommended_actions: ["Trim ABC"],
      unavailable_reason: RISK_REASON,
    },
    warnings: [],
    sector_breakdown: {},
    top3_concentration_pct: 0,
    positions_near_stop: [],
    avg_position_age_days: 0,
    avg_hold_days: 0,
    most_traded_tickers: [],
    config: {},
    total_return_pct: 0,
    regime: null,
    regime_analysis: null,
    cash_pct: 100,
    deployed_pct: 0,
    num_positions: 0,
    snapshots: [],
  } as unknown as IntelligenceBriefData;
}

beforeEach(() => {
  override = { useIntelligenceBrief: done(brief()) };
});

describe("helpers", () => {
  it("names an unscored component and an unknown risk level in words", () => {
    expect(componentUnavailable({ score: null, reason: "3 day(s) tracked; need 5" })).toBe("Not scored: 3 day(s) tracked; need 5.");
    expect(componentUnavailable({ score: 40, reason: null })).toBeNull();
    expect(riskLevelLabel({ overall_score: null, risk_level: "UNKNOWN" })).toBe("Not scored");
    expect(riskLevelLabel({ overall_score: 62, risk_level: "MODERATE" })).toBe("Moderate");
    expect(pivotLabel({ score: null, pivot_urgency: "unknown", pivot_recommended: false } as never)).toBe("Pivot not assessed");
  });
});

describe("classic snapshot with a null overall score", () => {
  it("keeps the diagnosis, components and recommendations and gives the reasons", () => {
    const t = text(html(<SnapshotView pid="max" />));
    expect(t).toContain("Not enough data to grade this strategy yet. Only 1 of 4 components have data.");
    expect(t).toContain("Only 1 of 4 components have data and Performance is not one of them");
    expect(t).toContain("Not graded");
    expect(t).toContain("Pivot not assessed");
    expect(t).not.toContain("No pivot flag");
    expect(t).toContain(`Risk not scored: ${RISK_REASON}.`);
    expect(t).toContain("Not scored: 1 equity snapshot(s); need 2 to measure a drawdown.");
    expect(t).toContain(STOP_NARRATIVE);
    expect(t).toContain("Concentration 91");
    expect(t).toContain("Stop Proximity 40");
    expect(t).toContain("Not scored: 3 day(s) tracked; need 5.");
    expect(t).toContain("Risk Control 82");
    expect(t).toContain("Trim ABC");
    expect(t).toContain("revisit as results accumulate");
    expect(t).not.toMatch(/Unavailable|UNKNOWN|UNAVAILABLE|NaN/);
    expect(t).not.toMatch(/Drawdown 0\b|Performance 0\b/);
  });

  it("draws a bar only for the component with a score", () => {
    const markup = html(<SnapshotView pid="max" />);
    expect(markup).not.toContain("width:0%");
    expect(markup.match(/<i><b style="width:82/g)).toHaveLength(1);
  });

  it("shows the real score, level and 'No pivot flag' when everything is scored", () => {
    const b = brief();
    b.health = { ...b.health, score: 72.2, grade: "B-", pivot_urgency: "none", unavailable_reason: null, grade_description: "Acceptable" };
    b.risk = { ...b.risk, overall_score: 61.5, risk_level: "MODERATE", risk_color: "yellow", unavailable_reason: null };
    override = { useIntelligenceBrief: done(b) };
    const t = text(html(<SnapshotView pid="max" />));
    expect(t).toContain("72");
    expect(t).toContain("B-");
    expect(t).toContain("No pivot flag");
    expect(t).toContain("Moderate");
  });
});

describe("world health tab with a null overall score", () => {
  it("keeps the diagnosis, components and recommendations and gives the reasons", () => {
    const t = text(html(<HealthTab pid="max" />));
    expect(t).toContain("Not enough data to grade this strategy yet. Only 1 of 4 components have data.");
    expect(t).toContain("Strategy Health, Not Graded");
    expect(t).toContain("Risk Control, Not Scored");
    expect(t).toContain(`Risk not scored: ${RISK_REASON}.`);
    expect(t).toContain("Not scored: 1 equity snapshot(s); need 2 to measure a drawdown.");
    expect(t).toContain("Not scored: 3 day(s) tracked; need 5.");
    expect(t).toContain(STOP_NARRATIVE);
    expect(t).toContain("Trim ABC");
    expect(t).toContain("revisit as results accumulate");
    expect(t).not.toContain("Not scored yet.");
    expect(t).not.toMatch(/Unavailable|UNKNOWN|NaN/);
  });

  it("draws bars only for components with a score", () => {
    const markup = html(<HealthTab pid="max" />);
    // Risk Control 82 (health); Concentration 91 and Stop Proximity 40 (risk)
    expect(markup.match(/<u /g)).toHaveLength(3);
    expect(markup).not.toContain("width:0%");
  });
});

describe("position inspector risk line with a null overall score", () => {
  const render = (risk: unknown) =>
    html(<RiskSection position={null} state={undefined} riskQuery={done(risk) as never} warningsQuery={done([]) as never} ticker="ABC" />);

  it("does not throw and shows the reason in place of a number", () => {
    let markup = "";
    expect(() => {
      markup = render(brief().risk);
    }).not.toThrow();
    const t = text(markup);
    expect(t).toContain("Not scored");
    expect(t).toContain(`Risk not scored: ${RISK_REASON}.`);
    expect(t).not.toMatch(/NaN|null|undefined/);
  });

  it("still prints the whole-number score when scored", () => {
    const t = text(render({ ...brief().risk, overall_score: 61.5, risk_level: "MODERATE", narrative: "Fine." }));
    expect(t).toContain("62");
    expect(t).toContain("Moderate");
  });
});

describe("all-clear sentences are not warnings or actions", () => {
  const ALL_CLEAR = "Maintain current strategy - all components healthy";

  it("drops the sources' all-clear lines and repeats, and keeps real actions", () => {
    expect(
      actionableRecommendations(
        ["Portfolio risk is well-managed - maintain current strategy", "Trim ABC"],
        [ALL_CLEAR, "No component with data is below its warning score", "No risk actions flagged by the components that have data", "Trim ABC"],
      ),
    ).toEqual(["Trim ABC"]);
    expect(actionableRecommendations(undefined, null)).toEqual([]);
  });

  it("keeps the all-clear out of the new view's Needs attention list and the classic actions list", () => {
    const b = brief();
    b.risk = { ...b.risk, recommended_actions: [] } as never;
    b.health = { ...b.health, recommendations: [ALL_CLEAR] } as never;
    override = { useIntelligenceBrief: done(b) };
    expect(text(html(<HealthTab pid="max" />))).not.toContain("all components healthy");
    expect(text(html(<HealthTab pid="max" />))).toContain("Nothing needs attention on this desk.");
    const classic = text(html(<SnapshotView pid="max" />));
    expect(classic).not.toContain("all components healthy");
    expect(classic).toContain("The sources recommend no actions.");
  });
});
