import type {
  BaseLineageEvent,
  ClosedTrade,
  DecisionTraceSummary,
  FactorSummaryEntry,
} from "../../lib/types";
import { decisionCounts } from "../lib/decisionCounts";
import type { DecisionTraceSummaryLite, FactorEfficacyDoc } from "../lib/types";

export type RecordKind = "all" | "trades" | "decisions";
export type RecordOutcome = "all" | "gain" | "loss" | "approved" | "modified" | "vetoed";
export type RecordWindow = "30D" | "90D" | "ALL";

export interface FactorRow {
  key: string;
  label: string;
  verdict: string;
  ic: number | null;
  n: number;
  winRate: number | null;
  contribution: number | null;
}

const FACTOR_ALIASES: Record<string, string> = {
  earnings: "earnings_growth",
  momentum: "price_momentum",
};

function canonicalFactor(value: string): string {
  return FACTOR_ALIASES[value] ?? value;
}

/** Lineage status in plain words. A trim that leaves shares is still held. */
export function lineageStatusLabel(status: string | null | undefined): string {
  switch (status) {
    case "held":
      return "held";
    case "partly_sold":
      return "partly sold, still held";
    case "closed":
      return "closed";
    case "unknown":
      return "unknown";
    case null:
    case undefined:
      return "status unavailable";
    default:
      return status.replace(/_/g, " ");
  }
}

export function labelize(value: string): string {
  return value
    .replace(/_/g, " ")
    .replace(/\b\w/g, (letter) => letter.toUpperCase());
}

export function mergeFactorRows(
  efficacy: FactorEfficacyDoc | null | undefined,
  summary: readonly FactorSummaryEntry[] = [],
): FactorRow[] {
  const summaryByKey = new Map(
    summary.map((entry) => [canonicalFactor(entry.factor), entry]),
  );
  const keys = new Set([
    ...Object.keys(efficacy?.factors ?? {}).map(canonicalFactor),
    ...summary.map((entry) => canonicalFactor(entry.factor)),
  ]);
  return [...keys]
    .map((key) => {
      const measuredEntry = Object.entries(efficacy?.factors ?? {}).find(
        ([factor]) => canonicalFactor(factor) === key,
      );
      const measured = measuredEntry?.[1];
      const legacy = summaryByKey.get(key);
      return {
        key,
        label: labelize(key),
        verdict: measured?.verdict ?? "UNKNOWN",
        ic: measured?.ic_mean ?? null,
        n: measured?.n ?? legacy?.total_trades ?? 0,
        winRate: legacy?.win_rate ?? null,
        contribution: legacy?.total_contribution ?? null,
      };
    })
    .sort((a, b) => {
      const aIc = a.ic == null ? -Infinity : Math.abs(a.ic);
      const bIc = b.ic == null ? -Infinity : Math.abs(b.ic);
      return bIc - aIc || a.label.localeCompare(b.label);
    });
}

export function lineageEventSummary(event: BaseLineageEvent): string {
  const parts: string[] = [];
  const composite = typeof event.composite === "number" ? event.composite : null;
  const delta = typeof event.score_delta === "number" ? event.score_delta : null;
  const action = typeof event.action === "string" ? event.action : null;
  const shares = typeof event.shares === "number" ? event.shares : null;
  const price = typeof event.price === "number" ? event.price : null;
  const pnl = typeof event.realized_pnl === "number" ? event.realized_pnl : null;
  const actionType = typeof event.action_type === "string" ? event.action_type : null;
  const outcome = typeof event.outcome === "string" ? event.outcome : null;
  const fieldName = typeof event.field_name === "string" ? event.field_name : null;
  const oldValue = typeof event.old_value === "number" ? event.old_value : null;
  const newValue = typeof event.new_value === "number" ? event.new_value : null;
  const source = typeof event.source === "string" ? event.source : null;
  if (action ?? actionType) parts.push((action ?? actionType)!.toUpperCase());
  if (shares != null) parts.push(`${shares.toLocaleString()} shares`);
  if (price != null) parts.push(`@ $${price.toFixed(2)}`);
  if (fieldName) parts.push(labelize(fieldName));
  if (oldValue != null && newValue != null) {
    parts.push(`${oldValue.toFixed(2)} → ${newValue.toFixed(2)}`);
  }
  if (composite != null) parts.push(`score ${composite.toFixed(1)}`);
  if (delta != null) parts.push(`Δ ${delta >= 0 ? "+" : ""}${delta.toFixed(1)}`);
  if (pnl != null) parts.push(`P&L ${pnl >= 0 ? "+" : "−"}$${Math.abs(pnl).toLocaleString()}`);
  if (outcome) parts.push(outcome);
  if (source) parts.push(`source ${source}`);
  return parts.join(" · ") || labelize(event.kind);
}

function withinWindow(date: string, window: RecordWindow, nowMs: number): boolean {
  if (window === "ALL") return true;
  const timestamp = new Date(date).getTime();
  if (!Number.isFinite(timestamp)) return false;
  const days = window === "30D" ? 30 : 90;
  return timestamp >= nowMs - days * 864e5;
}

export function filterTrades(
  trades: readonly ClosedTrade[],
  ticker: string,
  outcome: RecordOutcome,
  window: RecordWindow,
  nowMs: number,
): ClosedTrade[] {
  const query = ticker.trim().toUpperCase();
  return trades.filter((trade) => {
    if (query && !trade.ticker.toUpperCase().includes(query)) return false;
    if (!withinWindow(`${trade.exit_date}T12:00:00Z`, window, nowMs)) return false;
    if (outcome === "gain" && !(trade.pnl_pct != null && trade.pnl_pct > 0)) return false;
    if (outcome === "loss" && !(trade.pnl_pct != null && trade.pnl_pct < 0)) return false;
    if (["approved", "modified", "vetoed"].includes(outcome)) return false;
    return true;
  });
}

export function traceTimestamp(trace: DecisionTraceSummaryLite | DecisionTraceSummary): string {
  return (
    ("timestamp" in trace && trace.timestamp) ||
    ("started_at" in trace && trace.started_at) ||
    ("completed_at" in trace && trace.completed_at) ||
    ""
  );
}

export function filterTraces(
  traces: readonly DecisionTraceSummaryLite[],
  ticker: string,
  outcome: RecordOutcome,
  window: RecordWindow,
  nowMs: number,
): DecisionTraceSummaryLite[] {
  const query = ticker.trim().toUpperCase();
  return traces.filter((trace) => {
    if (query && !(trace.tickers ?? []).some((item) => item.toUpperCase().includes(query))) {
      return false;
    }
    if (!withinWindow(traceTimestamp(trace), window, nowMs)) return false;
    // Accepted means executable: approved as asked plus trimmed (counted apart since 2026-12-20).
    if (outcome === "approved") {
      const counts = decisionCounts(trace);
      if (!(counts.approved + (counts.modified ?? 0))) return false;
    }
    if (outcome === "modified" && !decisionCounts(trace).modified) return false;
    if (outcome === "vetoed" && !decisionCounts(trace).vetoed) return false;
    if (outcome === "gain" || outcome === "loss") return false;
    return true;
  });
}
