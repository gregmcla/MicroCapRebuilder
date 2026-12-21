/** Trade Review tri-state model (spec §3).
 *  Undecided by default; a reject without a reason does not count as decided;
 *  Arm Execution stays unavailable until every line is decided AND the accepted
 *  subset is engine-feasible. Internal values ("accept"/"reject"/"pass") match
 *  the backend decision API and are NOT UI labels (UI says Approve / Undecided /
 *  Pass / Reject). A Pass is decided with no reason: the trade is not executed and
 *  the PM is never told. A Reject is told to the PM as a fact. */

import type { QuoteProvenance, ReasonCode, ReviewedAction } from "../lib/types";

export type TriDecision = "accept" | "reject" | "pass" | null;

export interface RowDecision {
  decision: TriDecision;
  reason_code?: ReasonCode;
  note?: string;
}

export interface ReviewModel {
  rows: Record<string, RowDecision>;
  armed: boolean;
}

export const REASONS: ReasonCode[] = ["THESIS_WEAK", "SIZE", "DATA_DOUBT", "TIMING", "OTHER"];

/** Reason chips display with spaces (design copy); codes stay API-safe. */
export function reasonLabel(r: ReasonCode): string {
  return r.replace(/_/g, " ");
}

/** A trade the system doubts. It never rides along with an accept-all: the
 *  operator decides it on its own line, after reading the warning. */
export function isWarned(r: ReviewedAction): boolean {
  return (r.warnings?.length ?? 0) > 0;
}

export type ReviewAction =
  | { type: "decide"; id: string; decision: TriDecision }
  | { type: "reason"; id: string; reason: ReasonCode }
  | { type: "note"; id: string; note: string }
  | { type: "acceptAll"; ids: string[] }
  | { type: "undecideMany"; ids: string[] }
  | { type: "reapproveSells"; ids: string[] }
  | { type: "arm"; on: boolean }
  | { type: "hydrate"; rows: Record<string, RowDecision> };

export function reviewReducer(model: ReviewModel, action: ReviewAction): ReviewModel {
  switch (action.type) {
    case "decide": {
      const rows = { ...model.rows };
      if (action.decision === null) delete rows[action.id];
      else rows[action.id] = { ...rows[action.id], decision: action.decision };
      // any change to the decision set disarms (two-phase safety)
      return { rows, armed: false };
    }
    case "reason": {
      const cur = model.rows[action.id];
      if (!cur || cur.decision !== "reject") return model;
      return {
        rows: { ...model.rows, [action.id]: { ...cur, reason_code: action.reason } },
        armed: false,
      };
    }
    case "note": {
      const cur = model.rows[action.id];
      if (!cur) return model;
      return { ...model, rows: { ...model.rows, [action.id]: { ...cur, note: action.note } } };
    }
    case "acceptAll": {
      const rows = { ...model.rows };
      for (const id of action.ids) rows[id] = { decision: "accept" };
      return { rows, armed: false };
    }
    case "undecideMany": {
      const rows = { ...model.rows };
      for (const id of action.ids) delete rows[id];
      return { rows, armed: false };
    }
    case "reapproveSells": {
      const rows = { ...model.rows };
      for (const id of action.ids) rows[id] = { decision: "accept" };
      return { rows, armed: false };
    }
    case "arm":
      return { ...model, armed: action.on };
    case "hydrate":
      return { rows: action.rows, armed: false };
    default:
      return model;
  }
}

export interface ReviewDerived {
  total: number;
  decidedCount: number;
  allDecided: boolean;
  approvedIds: string[];
  /** Rejects that are complete (have a reason) — the only rejects that count. */
  rejectedComplete: Array<{ proposal_id: string; reason_code: ReasonCode; note?: string }>;
  rejectedCount: number;
  /** Lines the operator passed on: decided, not executed, never reported to the PM. */
  passedIds: string[];
}

/** A line is decided iff approved, or rejected WITH a reason (spec §3). */
export function derive(rows: ReviewedAction[], model: ReviewModel): ReviewDerived {
  const approvedIds: string[] = [];
  const rejectedComplete: ReviewDerived["rejectedComplete"] = [];
  const passedIds: string[] = [];
  let decidedCount = 0;
  for (const r of rows) {
    const id = r.original.proposal_id;
    const d = model.rows[id];
    if (d?.decision === "accept") {
      approvedIds.push(id);
      decidedCount++;
    } else if (d?.decision === "reject" && d.reason_code) {
      rejectedComplete.push({ proposal_id: id, reason_code: d.reason_code, note: d.note || undefined });
      decidedCount++;
    } else if (d?.decision === "pass") {
      passedIds.push(id);
      decidedCount++;
    }
  }
  return {
    total: rows.length,
    decidedCount,
    allDecided: rows.length > 0 && decidedCount === rows.length,
    approvedIds,
    rejectedComplete,
    rejectedCount: rejectedComplete.length,
    passedIds,
  };
}

/** What the closing line of an execute result may say about the journal.
 *  The backend writes a journal only when the desk's `journal_enabled` is not
 *  false (a missing key means on). `null` while the desk config is loading or
 *  unreadable: the line then makes no claim about the journal. */
export function deskJournalOn(config: Record<string, unknown> | null | undefined): boolean | null {
  if (!config) return null;
  return config.journal_enabled !== false;
}

/** The sentence under an execute result about the journal and evaluation record. */
export function closeoutLine(retryable: boolean | undefined, journalOn: boolean | null): string {
  if (retryable) {
    if (journalOn === true) return "This batch stays open. Your decisions were kept, and finished fills can’t replay. The journal and evaluation close once it resolves.";
    if (journalOn === false) return "This batch stays open. Your decisions were kept, and finished fills can’t replay. The evaluation record closes once it resolves. The journal is off for this desk.";
    return "This batch stays open. Your decisions were kept, and finished fills can’t replay. The evaluation record closes once it resolves.";
  }
  if (journalOn === true) return "This batch is closed. The journal and evaluation record are being written from this result.";
  if (journalOn === false) return "This batch is closed. The evaluation record is being written from this result. The journal is off for this desk, so no journal entry is written.";
  return "This batch is closed. The evaluation record is being written from this result.";
}

export function executionDisposition(
  status: number,
  executed: number,
  totalApproved: number,
  options: { retryable?: boolean; blocked?: boolean } = {},
): { label: string; cls: string } {
  if (status >= 400) return { label: "FAILED", cls: "bad" };
  if (options.retryable || options.blocked) return { label: "RETRYABLE", cls: "mixed" };
  if (executed === 0) return { label: "EXECUTION_DROPPED", cls: "bad" };
  if (executed < totalApproved) return { label: "PARTIALLY_FILLED", cls: "mixed" };
  return { label: "FILLED", cls: "good" };
}

export function quoteProvenanceLabel(quote?: QuoteProvenance | null): string | null {
  if (!quote) return null;
  const source = quote.source === "yfinance_extended_1m"
    ? quote.is_live ? "fresh extended 1m" : "observed extended 1m"
    : quote.source === "yfinance_last_observed_1m"
      ? "last observed 1m"
      : quote.source;
  const ageLabel = quote.age_seconds == null
    ? "age unknown"
    : quote.age_seconds < 60
      ? `${quote.age_seconds}s old`
      : quote.age_seconds < 3600
        ? `${Math.floor(quote.age_seconds / 60)}m old`
        : `${Math.floor(quote.age_seconds / 3600)}h old`;
  return `${source} · ${quote.quote_session} · ${ageLabel} · ${quote.quote_at}`;
}
