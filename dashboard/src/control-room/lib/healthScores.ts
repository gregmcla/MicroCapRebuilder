// Health and risk payloads leave a score null when its input is missing: a missing input is not a grade.
// These helpers turn that into plain words for every pane, so no pane prints 0, an empty bar or a bare
// "Unavailable" where the payload says why.
import type { HealthComponent, RiskComponent, RiskScoreboard, StrategyHealth } from "../../lib/types";

export function finiteScore(value: number | null | undefined): number | null {
  return typeof value === "number" && Number.isFinite(value) ? value : null;
}

/** First letter up, one closing full stop. */
export function sentence(text: string): string {
  const t = text.trim();
  if (!t) return t;
  const s = t[0].toUpperCase() + t.slice(1);
  return /[.!?]$/.test(s) ? s : `${s}.`;
}

/** Sentence-case a payload level such as "MODERATE" ("UNKNOWN" and null read "Not scored"). */
export function riskLevelLabel(risk: Pick<RiskScoreboard, "overall_score" | "risk_level"> | null | undefined): string {
  if (!risk || finiteScore(risk.overall_score) == null) return "Not scored";
  const level = (risk.risk_level ?? "").trim();
  if (!level || level.toUpperCase() === "UNKNOWN") return "Not scored";
  return level[0].toUpperCase() + level.slice(1).toLowerCase();
}

/** Why the overall risk score is missing, or null when it is scored. */
export function riskUnavailable(risk: RiskScoreboard | null | undefined): string | null {
  if (!risk) return "The source returned no risk assessment.";
  if (finiteScore(risk.overall_score) != null) return null;
  return sentence(risk.unavailable_reason || "Not enough data to score risk yet");
}

/** Why the overall strategy grade is missing, or null when it is graded. */
export function healthUnavailable(health: StrategyHealth | null | undefined): string | null {
  if (!health) return "The source returned no health assessment.";
  if (finiteScore(health.score) != null) return null;
  return sentence(health.unavailable_reason || health.grade_description || "Not enough data to grade this strategy yet");
}

export function healthGradeLabel(health: StrategyHealth | null | undefined): string {
  return health && finiteScore(health.score) != null && health.grade ? health.grade : "Not graded";
}

/** Pivot header line; an ungraded strategy has not been assessed, which is not "no pivot flag". */
export function pivotLabel(health: StrategyHealth | null | undefined): string {
  if (!health || finiteScore(health.score) == null || health.pivot_urgency === "unknown") return "Pivot not assessed";
  return health.pivot_recommended ? "Pivot flagged" : "No pivot flag";
}

/** A component's missing-data line, or null when it has a score. */
export function componentUnavailable(c: Pick<RiskComponent | HealthComponent, "score" | "reason"> & { available?: boolean; narrative?: string }): string | null {
  if (finiteScore(c.score) != null && c.available !== false) return null;
  const reason = c.reason?.trim();
  if (reason) return sentence(`Not scored: ${reason}`);
  const narrative = c.narrative?.trim();
  return narrative ? sentence(narrative) : "Not scored: not enough data.";
}

// The health and risk sources end their recommendation lists with a sentence when nothing is wrong
// ("all components healthy"). That is not an action; listed beside warnings it reads as an alarm that
// says "healthy". (A "not enough history" note stays: it says why there is no grade.)
const NOT_AN_ACTION = [
  /all components healthy/i,
  /no component with data is below/i,
  /no risk actions flagged/i,
  /well-managed\s*[-–—]\s*maintain current strategy/i,
];

/** Recommendations that ask for something: no all-clear sentence, no repeats. */
export function actionableRecommendations(...lists: Array<readonly string[] | null | undefined>): string[] {
  return lists
    .flatMap((list) => [...(list ?? [])])
    .filter((text, index, all) => all.indexOf(text) === index)
    .filter((text) => !NOT_AN_ACTION.some((pattern) => pattern.test(text)));
}
