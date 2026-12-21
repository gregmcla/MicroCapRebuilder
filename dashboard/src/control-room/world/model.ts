// Pure adapters from API data to what the Liquid Metal world shows. No React, no side effects.
import type { PortfolioState, PortfolioSummary, Position } from "../../lib/types";
import { isHot, stopDistance } from "../lib/derive";
import type { DeskStatus, Obligation } from "../lib/types";
import { usd } from "../lib/format";
import type { SceneCandidate, SceneDesk, ScenePosition } from "./engine/scene";

/** Each desk's color. Known desks keep the colors approved in the design; new ones take the next free pair. */
const KNOWN: Record<string, [string, string]> = {
  max: ["#E9B44C", "#F4D08A"],
  max2: ["#3FC6EE", "#8FDDF5"],
  "asymmetric-catalyst-hunters": ["#E25FB8", "#F2A0D6"],
  durablevalue: ["#3DD08E", "#8FE6BD"],
  agenteconomy: ["#9B7CFF", "#C4B2FF"],
  paperworkarbitrage: ["#FF7A5C", "#FFB3A0"],
  "unloved-microcap-cash-cows": ["#9A8E86", "#BDB5AF"],
};
const SPARE: [string, string][] = [
  ["#7BD8C4", "#B4EADF"],
  ["#D9C94F", "#EBE199"],
  ["#7C9DFF", "#B5C8FF"],
  ["#F08FB0", "#F8C3D6"],
];
export function deskColors(ids: readonly string[]): Map<string, [string, string]> {
  const out = new Map<string, [string, string]>();
  let spare = 0;
  for (const id of ids) out.set(id, KNOWN[id] ?? SPARE[spare++ % SPARE.length]);
  return out;
}

/** Keep the approved ring order for known desks so orbs don't swap places between visits. */
const ORDER = ["asymmetric-catalyst-hunters", "max", "durablevalue", "agenteconomy", "paperworkarbitrage", "unloved-microcap-cash-cows", "max2"];
export function ringOrder<T extends { id: string }>(desks: readonly T[]): T[] {
  const rank = (id: string) => {
    const i = ORDER.indexOf(id);
    return i < 0 ? ORDER.length : i;
  };
  return [...desks].sort((a, b) => rank(a.id) - rank(b.id));
}

const titleCase = (s: string) => s.toLowerCase().replace(/\b[a-z]/g, (c) => c.toUpperCase());

/** The stop that fires: effective_stop, else the fixed stop (same rule as derive.ts stopDistance). */
export const operativeStop = (p: Position): number | null => p.effective_stop || p.stop_loss || null;

export function scenePosition(p: Position & { sector?: string | null }): ScenePosition {
  return {
    ticker: p.ticker,
    value: p.market_value,
    pnlPct: p.unrealized_pnl_pct,
    price: p.current_price,
    stop: operativeStop(p),
    sector: p.sector ?? "",
  };
}

/** One short line under a desk's orb, most urgent first. Calm desks get none. */
export function deskSignalText(pid: string, obligations: readonly Obligation[], status: DeskStatus | undefined, state: PortfolioState | undefined): string | null {
  const review = obligations.find((o) => o.kind === "pending_batch" && o.portfolio_id === pid);
  if (review) return "Trades To Review";
  if (status?.analyzing || obligations.some((o) => o.kind === "analysis_running" && o.portfolio_id === pid)) return "Analyzing Now";
  const problem = obligations.find((o) => o.portfolio_id === pid && o.kind !== "pending_batch" && o.kind !== "analysis_running");
  if (problem) return titleCase(problem.headline.split(" · ")[0].replace(/^⚠\s*/, ""));
  const hot = (state?.positions ?? []).filter(isHot).sort((a, b) => (stopDistance(a) ?? 0) - (stopDistance(b) ?? 0));
  if (hot.length) {
    const gap = stopDistance(hot[0]) ?? 0;
    return `${hot[0].ticker} ${Math.abs(gap).toFixed(1)}% ${gap < 0 ? "Below" : "From"} Stop`;
  }
  return null;
}

export function buildSceneDesks(
  desks: readonly PortfolioSummary[],
  states: ReadonlyMap<string, PortfolioState>,
  statuses: ReadonlyMap<string, DeskStatus>,
  obligations: readonly Obligation[],
  candidates: ReadonlyMap<string, SceneCandidate[]>,
): SceneDesk[] {
  const ordered = ringOrder(desks);
  const colors = deskColors(ordered.map((d) => d.id));
  return ordered.map((d) => {
    const st = states.get(d.id);
    const [hue, text] = colors.get(d.id) ?? SPARE[0];
    const paused = d.status === "paused";
    const incubating = d.status === "incubating";
    return {
      id: d.id,
      name: d.name,
      equity: d.equity,
      day: d.day_pnl,
      dayLabel: `${usd(d.day_pnl, { sign: true })} Today`,
      note: paused ? "Paused" : incubating ? "Incubating" : null,
      signal: paused ? null : deskSignalText(d.id, obligations, statuses.get(d.id), st),
      dim: paused,
      hue,
      text,
      positions: (st?.positions ?? []).map(scenePosition),
      candidates: candidates.get(d.id) ?? [],
    };
  });
}

export type NextMove = { text: string; action: string | null; href: string | null };

/** The one thing worth saying on Home, most urgent first. */
export function nextMove(
  desks: readonly PortfolioSummary[],
  states: ReadonlyMap<string, PortfolioState>,
  obligations: readonly Obligation[],
  links: { review(id: string, mode?: string): string; analyze(id: string): string; desk(id: string): string },
): NextMove {
  const review = obligations.find((o) => o.kind === "pending_batch");
  if (review) return { text: `${review.name} has trades waiting for you`, action: "Review And Commit", href: links.review(review.portfolio_id, review.batch?.mode) };
  const running = obligations.find((o) => o.kind === "analysis_running");
  if (running) return { text: `${running.name} is analyzing now`, action: "Watch", href: links.analyze(running.portfolio_id) };
  let worst: { desk: PortfolioSummary; ticker: string; gap: number } | null = null;
  for (const desk of desks)
    for (const p of (states.get(desk.id)?.positions ?? []).filter(isHot)) {
      const gap = stopDistance(p) ?? Infinity;
      if (!worst || gap < worst.gap) worst = { desk, ticker: p.ticker, gap };
    }
  if (worst)
    return {
      text: `${worst.ticker} in ${worst.desk.name} is ${Math.abs(worst.gap).toFixed(1)}% ${worst.gap < 0 ? "below" : "above"} its stop`,
      action: "Open Desk",
      href: links.desk(worst.desk.id),
    };
  return { text: "Nothing needs you", action: null, href: null };
}

/** Real session wording. The app's market_status tells after hours from closed. */
export function sessionLabel(marketStatus: string | undefined): string {
  switch (marketStatus) {
    case "OPEN":
      return "Market Open";
    case "PRE_MARKET":
      return "Pre-Market";
    case "AFTER_HOURS":
      return "After Hours";
    case "CLOSED":
    case "WEEKEND":
      return "Market Closed";
    default:
      return "";
  }
}

/** Biggest real gain first, biggest loss last. A name with no known move sits with the flat ones
 *  rather than reading as a loss. */
export function byRealMove<T extends { move?: number | null }>(list: readonly T[]): T[] {
  return [...list].sort((a, b) => (b.move ?? 0) - (a.move ?? 0));
}
