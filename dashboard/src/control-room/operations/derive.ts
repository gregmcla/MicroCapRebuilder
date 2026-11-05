import type { DayLog, Transaction } from "../../lib/types";
import type { SystemEvent } from "../lib/types";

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
      total_value: Math.round(transaction.total_value * 100) / 100,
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
