/** Pure Home helpers: per-desk status, the default selection, and the last
 * full session. Kept apart from the components for fast refresh. */
import { useMemo } from "react";
import type { PortfolioState, PortfolioSummary, Snapshot } from "../../lib/types";
import { isHot, stopDistance } from "../lib/derive";
import { useLatestCall, useObligations } from "../lib/hooks";
import type { DeskStatus, LatestCall, Obligation } from "../lib/types";

export const BENCH: Record<string, string> = {
  "^GSPC": "S&P 500",
  "^RUT": "Russell 2000",
  "^NDX": "Nasdaq 100",
  "^IXIC": "Nasdaq",
};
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
export function sessionLabel(date: string): string {
  return WEEKDAY[new Date(`${date}T12:00:00`).getDay()] ?? date;
}

/** A desk against its own benchmark, both from its daily snapshots and
 * normalized to the first one, so the header and the chart agree. */
export function snapshotSeries(snapshots: Snapshot[] | undefined) {
  const rows = (snapshots ?? []).filter((s) => Number.isFinite(s.total_equity) && s.total_equity > 0);
  const first = rows[0];
  if (!first || rows.length < 3) return null;
  const base = rows.find((s) => s.benchmark_value)?.benchmark_value ?? null;
  const desk = rows.map((s) => (s.total_equity / first.total_equity - 1) * 100);
  const bench = base ? rows.map((s) => (s.benchmark_value ? (s.benchmark_value / base - 1) * 100 : null)) : [];
  const deskEnd = desk.at(-1) ?? 0;
  const benchEnd = bench.filter((v): v is number => v !== null).at(-1) ?? null;
  const since = new Date(`${first.date}T12:00:00`).toLocaleDateString("en-US", { month: "short", day: "numeric" });
  return { desk, bench, deskEnd, benchEnd, since, sessions: rows.length };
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
    (o) => (o.kind === "frozen_quotes" || o.kind === "over_cap") && o.portfolio_id === pid,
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

export function leadSentence(text: string): string {
  return (text.match(/^.+?[.!?](?=\s+[A-Z"“(]|\s*$)/)?.[0] ?? text).trim();
}
export function decidedAt(value: string | undefined): string {
  const date = new Date(value ?? "");
  if (Number.isNaN(date.getTime())) return "";
  const days = (Date.now() - date.getTime()) / 86_400_000;
  return date.toLocaleString("en-US", {
    ...(days > 6 ? { month: "short", day: "numeric" } : { weekday: "short" }),
    hour: "numeric",
    minute: "2-digit",
  });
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

/** One line for the latest full Analyze: when it ran and what came of it. */
export function describeCall(call: LatestCall | undefined): { thesis: string; line: string } {
  if (!call?.trace_id) return { thesis: "", line: "" };
  const buys = call.buys ?? 0,
    sells = call.sells ?? 0;
  const trades = buys + sells
    ? [buys && `${buys} buy${buys === 1 ? "" : "s"}`, sells && `${sells} sell${sells === 1 ? "" : "s"}`]
        .filter(Boolean)
        .join(", ")
    : "held";
  return { thesis: call.thesis ?? "", line: [decidedAt(call.timestamp), trades].filter(Boolean).join(" · ") };
}

/** The desk's latest full Analyze in brief, from one small server summary. */
export function useLatestDecision(pid: string) {
  const call = useLatestCall(pid);
  return { ready: !call.isPending, ...describeCall(call.data) };
}

/** Identity hues, one per desk slot, used only for desk identity (never for
 * profit, loss or action). Spatial order comes from the registry. */
export const DESK_HUES = ["#8EA8FF", "#D9B26F", "#6FD0E0", "#D08BE8", "#9FD38A", "#E89C7A"];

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
