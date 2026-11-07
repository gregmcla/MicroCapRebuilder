/** Pure Home helpers: per-desk status, the default selection, and the last
 * full session. Kept apart from the components for fast refresh. */
import { useMemo } from "react";
import type { PortfolioState, PortfolioSummary, Snapshot } from "../../lib/types";
import type { EquityCurveDoc } from "../lib/types";
import { isHot, stopDistance } from "../lib/derive";
import { useObligations } from "../lib/hooks";
import type { DeskStatus, Obligation } from "../lib/types";

/** Obligation kinds that mean something is wrong with a desk (not a task). */
export const PROBLEM_KINDS: ReadonlyArray<Obligation["kind"]> = [
  "frozen_quotes",
  "over_cap",
  "ai_bypassed",
  "ledger_divergence",
  "blocked_sell",
  "preservation_unreadable",
];

const WEEKDAY = ["Sun", "Mon", "Tue", "Wed", "Thu", "Fri", "Sat"];

/** The last full trading session in a desk's daily snapshots (weekend
 * snapshots record off-session commits, not a session). */
export function lastSession(snapshots: Snapshot[] | undefined): Snapshot | null {
  return (
    [...(snapshots ?? [])].reverse().find((s) => {
      const day = new Date(`${s.date}T12:00:00`).getDay();
      return day !== 0 && day !== 6;
    }) ?? null
  );
}
/** A session's P&L and percent: close to close where the day saved it, else the
 * change in equity between two updates, which can carry after-hours prices. */
export function sessionMove(session: Snapshot): { pnl: number; pct: number } {
  const pnl = session.regular_session_pnl;
  if (pnl === null || pnl === undefined) return { pnl: session.day_pnl, pct: session.day_pnl_pct };
  const opened = session.total_equity - pnl;
  return { pnl, pct: opened > 0 ? (pnl / opened) * 100 : 0 };
}
export function sessionLabel(date: string): string {
  return WEEKDAY[new Date(`${date}T12:00:00`).getDay()] ?? date;
}

/** A desk's all-time return, session by session (percent, starting at 0).
 * Each day's P&L is chained against the equity it was earned on, so a deposit
 * is not a gain, the same rule as the fleet Book curve. Needs three sessions. */
export function allTimeCurve(points: EquityCurveDoc["points"] | undefined): number[] | null {
  const rows = (points ?? []).filter((p) => Number.isFinite(p.total_equity) && p.total_equity > 0);
  if (rows.length < 3) return null;
  let index = 1;
  const values = [0];
  for (const row of rows.slice(1)) {
    const pnl = row.day_pnl ?? 0;
    const prior = row.total_equity - pnl;
    if (prior > 0) index *= 1 + pnl / prior;
    values.push((index - 1) * 100);
  }
  return values;
}

/** The fleet's year-to-date return, in percent, or null while any desk's
 * history is still loading. In the year MCR began, the year starts with MCR,
 * so it is the all-time return. From the next year on it runs from Jan 1:
 * P&L booked since then over the equity the year started with (each desk's
 * last session of the prior year, or its first opening equity if it was born
 * this year). Day P&L is used so a deposit is not counted as return. */
export function ytdReturn(
  curves: (EquityCurveDoc["points"] | undefined)[],
  year: number,
  allTimePct: number,
): number | null {
  if (!curves.length || curves.some((c) => !c)) return null;
  const all = curves as EquityCurveDoc["points"][];
  const firstYears = all.filter((c) => c.length).map((c) => Number(c[0].date.slice(0, 4)));
  if (!firstYears.length || Math.min(...firstYears) >= year) return allTimePct;
  const jan1 = `${year}-01-01`;
  let pnl = 0,
    base = 0;
  for (const rows of all) {
    const before = rows.filter((r) => r.date < jan1);
    const during = rows.filter((r) => r.date >= jan1);
    if (!during.length) continue;
    pnl += during.reduce((sum, r) => sum + (r.day_pnl ?? 0), 0);
    base += before.length ? before[before.length - 1].total_equity : during[0].total_equity - (during[0].day_pnl ?? 0);
  }
  return base > 0 ? (pnl / base) * 100 : null;
}

export function shortDate(date: string): string {
  return new Date(`${date.slice(0, 10)}T12:00:00`).toLocaleDateString("en-US", { month: "short", day: "numeric" });
}

/** A price under its stop reads "below", never "-17.6% from stop". */
export function stopText(ticker: string, gap: number): string {
  return gap < 0 ? `${ticker} ${Math.abs(gap).toFixed(1)}% below stop` : `${ticker} ${gap.toFixed(1)}% from stop`;
}

export interface DeskSignal {
  tone: "review" | "running" | "risk" | "problem";
  text: string;
}
/** One line of status per desk, most urgent first; calm desks get none. */
export function deskSignal(
  pid: string,
  obligations: Obligation[],
  status: DeskStatus | undefined,
  state: PortfolioState | undefined,
): DeskSignal | null {
  const review = obligations.find((o) => o.kind === "pending_batch" && o.portfolio_id === pid);
  if (review) {
    const n = review.batch?.total ?? (review.batch ? review.batch.buys + review.batch.sells : 0);
    return { tone: "review", text: `${n || "Trades"} to review` };
  }
  if (status?.analyzing || obligations.some((o) => o.kind === "analysis_running" && o.portfolio_id === pid))
    return { tone: "running", text: "Analyzing now" };
  const problem = obligations.find(
    (o) => PROBLEM_KINDS.includes(o.kind) && o.portfolio_id === pid,
  );
  if (problem) return { tone: "problem", text: problem.headline };
  const hot = (state?.positions ?? [])
    .filter(isHot)
    .sort((a, b) => (stopDistance(a) ?? 0) - (stopDistance(b) ?? 0));
  if (hot.length)
    return {
      tone: "risk",
      text: stopText(hot[0].ticker, stopDistance(hot[0]) ?? 0),
    };
  return null;
}

export function useHomeSignals(
  desks: PortfolioSummary[],
  statusById: Map<string, DeskStatus>,
  stateById: Map<string, PortfolioState>,
) {
  const { data } = useObligations();
  const obligations = useMemo(() => data?.items ?? [], [data]);
  const signals = useMemo(
    () =>
      new Map(
        desks.map((d) => [d.id, deskSignal(d.id, obligations, statusById.get(d.id), stateById.get(d.id))]),
      ),
    [desks, obligations, statusById, stateById],
  );
  return { obligations, signals };
}

/** Identity hues, one per desk slot, used only for desk identity (never for
 * profit, loss or action). One family: the same saturation and lightness
 * (HSL 70%, 72%) at different hues, so the desks read as related.
 * Spatial order comes from the registry. */
export const DESK_HUES = ["#869DEA", "#EAC886", "#86E0EA", "#D986EA", "#93EA86", "#EA9D86"];

/** Weekday session dates ending at the last session on or before today, one
 * per curve point. Holidays are not modeled, so placement can drift by a day. */
export function sessionDates(count: number, now = new Date()): Date[] {
  const day = new Date(now.getFullYear(), now.getMonth(), now.getDate());
  while (day.getDay() === 0 || day.getDay() === 6) day.setDate(day.getDate() - 1);
  const out: Date[] = [];
  while (out.length < count) {
    if (day.getDay() !== 0 && day.getDay() !== 6) out.unshift(new Date(day));
    day.setDate(day.getDate() - 1);
  }
  return out;
}
