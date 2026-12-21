import type { DayLog, PipelineJob, Transaction } from "../../lib/types";
import type { MarketViewDoc, MarketViewRow, SystemEvent } from "../lib/types";

export type OperationsStream =
  | "ALL"
  | "TRADES"
  | "ANALYZE"
  | "EXECUTE"
  | "SCAN"
  | "BOOKS"
  | "MAINT"
  | "WARNINGS";

export interface OperationsRow {
  id: string;
  ts: string;
  stream: Exclude<OperationsStream, "ALL" | "WARNINGS">;
  level: "ok" | "warn" | "fault";
  portfolioId: string | null;
  headline: string;
  detail: string;
  source: "event ledger" | "transaction ledger" | "pipeline log";
  meta: Record<string, unknown>;
  ticker?: string;
  traceId?: string | null;
}

export function eventRows(events: readonly SystemEvent[]): OperationsRow[] {
  return events.map((event, index) => ({
    id: `event:${event.ts}:${event.kind}:${index}`,
    ts: event.ts,
    stream: (["ANALYZE", "EXECUTE", "SCAN", "BOOKS", "MAINT"].includes(event.kind)
      ? event.kind
      : "MAINT") as OperationsRow["stream"],
    level: event.level,
    portfolioId: event.portfolio_id,
    headline: event.text,
    detail: event.portfolio_id ? `Portfolio · ${event.portfolio_id}` : "Fleet-wide",
    source: "event ledger",
    meta: event.meta ?? {},
  }));
}

export function transactionRows(
  transactions: readonly Transaction[],
  portfolioId: string,
): OperationsRow[] {
  return transactions.map((transaction) => ({
    id: `transaction:${transaction.transaction_id}`,
    ts: transaction.date,
    stream: "TRADES",
    level: "ok",
    portfolioId,
    headline: `${transaction.action} ${transaction.shares.toLocaleString()} ${transaction.ticker} @ $${transaction.price.toFixed(2)}`,
    detail: `${transaction.realized_pnl == null ? "Realized P&L not supplied" : `Realized P&L ${transaction.realized_pnl >= 0 ? "+" : "−"}$${Math.abs(transaction.realized_pnl).toLocaleString()}`} · ${transaction.reason || "reason unavailable"}`,
    source: "transaction ledger",
    meta: {
      transaction_id: transaction.transaction_id,
      proposal_id: transaction.source_proposal_id,
      total_value: transaction.total_value,
    },
    ticker: transaction.ticker,
    traceId: transaction.source_trace_id,
  }));
}

export function pipelineRows(days: readonly DayLog[]): OperationsRow[] {
  return days.flatMap((day) =>
    day.events.map((event, index) => ({
      id: `pipeline:${day.date}:${event.time}:${index}`,
      ts: `${day.date}T${event.time || "00:00"}:00`,
      stream:
        event.type === "scan"
          ? "SCAN"
          : event.type === "execute"
            ? "EXECUTE"
            : event.type === "update"
              ? "BOOKS"
              : "MAINT",
      level: event.type === "failed" ? "fault" : event.type === "api_restart" ? "warn" : "ok",
      portfolioId: null,
      headline: event.detail,
      detail: `${event.type.replace("_", " ")} · ${day.date} ${event.time}`,
      source: "pipeline log",
      meta: {},
    })),
  );
}

export function filterOperations(
  rows: readonly OperationsRow[],
  stream: OperationsStream,
  portfolioId: string | null,
): OperationsRow[] {
  return [...rows]
    .filter((row) => {
      if (portfolioId && row.portfolioId !== portfolioId) return false;
      if (stream === "ALL") return true;
      if (stream === "WARNINGS") return row.level !== "ok";
      return row.stream === stream;
    })
    .sort((a, b) => new Date(b.ts).getTime() - new Date(a.ts).getTime());
}

const word = (s: string) => s.charAt(0) + s.slice(1).toLowerCase();

/** The benchmarks a scope reads: the desk's own, or every active desk's. */
export function scopedMarketViews(doc: MarketViewDoc | undefined, pid: string | null): MarketViewRow[] {
  const views = doc?.views ?? [];
  return pid ? views.filter((v) => v.desks.includes(pid)) : views;
}

/** "Up, Stormy" for a known view, "Unknown" otherwise. */
export function marketViewHeadline(v: MarketViewRow): string {
  if (v.status !== "OK") return "Unknown";
  const trend = v.trend ? word(v.trend) : "Unknown";
  return `${trend}, ${v.weather ? word(v.weather) : "Weather Unknown"}`;
}

/** One plain line of input health: the last bar it read, or why it is unknown. */
export function marketViewHealth(v: MarketViewRow): string {
  if (v.status !== "OK") return v.reason ?? "No reason recorded.";
  const bars = `${v.bars_used ?? 0} bars to ${v.last_bar_date ?? "an unknown date"}`;
  return v.weather ? bars : `${bars}; risk weather: ${v.weather_reason ?? "unknown"}`;
}

/** What a pipeline job's result reads as. A log that could not be read is "Unknown", never "Failed",
 *  and a job with no per-desk counts says what it knows (it ran, or it exited with an error). */
export function jobLabel(job: PipelineJob | undefined): string {
  if (!job) return "";
  switch (job.status) {
    case "missing":
      return "Missing";
    case "unknown":
      return "Unknown";
    case "skipped":
      return "Skipped";
    case "not_scheduled":
      return "Market closed";
    case "pending":
      return "Not run yet";
    case "by_approval": {
      const n = job.trades ?? 0;
      return n ? `${n} trade${n === 1 ? "" : "s"}` : "No trades";
    }
    case "failed":
      return job.ok == null ? "Failed" : `Failed, ${job.failed ?? 0} of ${job.ok + (job.failed ?? 0)}`;
    default:
      if (job.ok == null) return job.reason ? "OK, with warnings" : "OK";
      return `${job.ok} of ${job.ok + (job.failed ?? 0)}`;
  }
}
