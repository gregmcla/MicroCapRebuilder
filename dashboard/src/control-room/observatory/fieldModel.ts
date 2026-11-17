/** Read-only projections for the Decision Field. Coordinates and animation never
 * infer a proposal, validation result, historical position, or funding edge. */
import type { AnalyzeProgressDoc } from "../../lib/api";
import type { PortfolioState } from "../../lib/types";
import type { DecisionTraceDoc, PendingSlot } from "../lib/types";
import { progressStageVisual } from "./progressStage";

export type FieldPhase = "book" | "discovery" | "pm" | "validation" | "review";
export interface FieldEvent {
  id: string;
  title: string;
  detail: string;
  atMs: number | null;
  phase: FieldPhase;
  payload: Record<string, unknown>;
}
export interface FieldCandidate {
  ticker: string;
  score: number | null;
  sector: string;
  /** Percent move over the last five daily closes. Null when unknown, and for runs before it was recorded. */
  move: number | null;
}
export interface FieldProposal {
  id: string;
  ticker: string;
  action: string;
  shares: number | null;
  price: number | null;
  status: "passed" | "modified" | "rejected" | "unverified";
  rationale: string;
  validation: string;
  inPacket: boolean;
}
export interface DecisionNote {
  subject: string;
  hypothesis: string;
  watch: string;
  invalidation: string;
}
export interface PmDecision {
  thesis: string;
  notes: DecisionNote[];
}
export interface FieldBookRow {
  ticker: string;
  current: number;
  proposed: number;
}
export interface FieldProjection {
  rows: FieldBookRow[];
  equity: number;
  available: boolean;
  reason: string;
}

export function record(value: unknown): Record<string, unknown> {
  return value != null && typeof value === "object" && !Array.isArray(value)
    ? (value as Record<string, unknown>)
    : {};
}
export function records(value: unknown): Record<string, unknown>[] {
  return Array.isArray(value) ? value.map(record) : [];
}
export function finite(value: unknown): number | null {
  return typeof value === "number" && Number.isFinite(value) ? value : null;
}
export function string(value: unknown): string {
  return typeof value === "string" ? value : "";
}
export function traceStep(trace: DecisionTraceDoc | undefined, name: string) {
  return trace?.steps?.filter((s) => (s.step_name ?? s.name) === name).at(-1);
}
export function completedTrace(
  progress: AnalyzeProgressDoc | undefined,
): string | null {
  return (
    string(
      progress?.stages?.find((s) => s.name === "done")?.payload?.trace_id,
    ) || null
  );
}
export function progressMatchesTrace(
  progress: AnalyzeProgressDoc | undefined,
  traceId: string | null,
): boolean {
  return !!traceId && completedTrace(progress) === traceId;
}
export function phaseFor(name: string): FieldPhase {
  if (name === "done" || name === "result_assemble") return "review";
  if (
    name === "pm_decided" ||
    name === "ai_allocator_parse" ||
    name === "ai_allocator_validate"
  )
    return "validation";
  if (
    name.startsWith("pm_") ||
    name === "ai_allocator_prompt" ||
    name === "ai_allocator_call"
  )
    return "pm";
  if (
    name.startsWith("scan_") ||
    name.startsWith("watchlist_") ||
    name === "scored"
  )
    return "discovery";
  return "book";
}
const traceLabels: Record<string, [string, string]> = {
  regime_detection: ["Market context loaded", "Recorded market regime."],
  market_view: ["Market view loaded", "Recorded trend and risk weather."],
  layer1_risk: ["Risk sweep complete", "Recorded position checks and flags."],
  watchlist_scoring: [
    "Candidate board ready",
    "Recorded candidates; scores are not approval.",
  ],
  ai_allocator_prompt: [
    "PM context assembled",
    "The recorded input was assembled for this call.",
  ],
  ai_allocator_call: [
    "PM response received",
    "Final output is recorded; token arrival times are not stored.",
  ],
  ai_allocator_parse: [
    "Proposals parsed",
    "Raw proposals, before deterministic validation.",
  ],
  ai_allocator_validate: [
    "Validation complete",
    "Recorded validator results, matched by proposal ID.",
  ],
  ai_allocator_fallback: [
    "PM fallback",
    "The provider path did not produce the final plan.",
  ],
  result_assemble: [
    "Decision recorded",
    "The analysis packet was assembled. This is not execution.",
  ],
};
export function fieldEvents(
  progress: AnalyzeProgressDoc | undefined,
  trace?: DecisionTraceDoc,
): FieldEvent[] {
  if (progress?.stages?.length)
    return progress.stages.map((s, i) => {
      const v = progressStageVisual(s);
      return {
        id: `${s.name}:${i}`,
        title: v?.title ?? s.name,
        detail: v?.detail ?? "",
        atMs: finite(s.at_ms),
        phase: phaseFor(
          s.name === "failed" && i > 0 ? progress.stages![i - 1].name : s.name,
        ),
        payload: s.payload,
      };
    });
  const origin = Date.parse(trace?.started_at ?? "");
  return (trace?.steps ?? [])
    .filter((s) => (s.step_name ?? s.name) !== "execute")
    .map((s, i) => {
      const name = s.step_name ?? s.name ?? "step";
      const start = Date.parse(s.started_at ?? "");
      const labels = traceLabels[name];
      return {
        id: `${name}:${i}`,
        title: labels?.[0] ?? name.replace(/_/g, " "),
        detail:
          string(s.error) ||
          (name === "ai_allocator_fallback" ? string(s.reason) : labels?.[1]) ||
          "Recorded step.",
        atMs:
          Number.isFinite(start) && Number.isFinite(origin)
            ? Math.max(0, start - origin + (s.duration_ms ?? 0))
            : null,
        phase: phaseFor(name),
        payload: s,
      };
    });
}
export function candidatesAt(events: FieldEvent[]): FieldCandidate[] {
  const source = [...events]
    .reverse()
    .find(
      (e) =>
        Array.isArray(e.payload.cast) ||
        Array.isArray(e.payload.candidate_symbols) ||
        Array.isArray(e.payload.candidates),
    );
  const p = source?.payload;
  const rows = records(p?.cast ?? p?.candidate_symbols ?? p?.candidates);
  const seen = new Set<string>();
  return rows.flatMap((r) => {
    const ticker = string(r.t ?? r.ticker).toUpperCase();
    if (!ticker || seen.has(ticker)) return [];
    seen.add(ticker);
    return [
      {
        ticker,
        score: finite(r.s ?? r.score),
        sector: string(r.sec ?? r.sector),
        move: finite(r.m5),
      },
    ];
  });
}
export function stageNumber(events: FieldEvent[], key: string): number | null {
  for (const e of [...events].reverse()) {
    const v = finite(e.payload[key]);
    if (v !== null) return v;
  }
  return null;
}

/** Trace validation reasons outrank model prose; packet membership is separate
 * from passing validation (mode filtering and later packet disposition matter). */
export function fieldProposals(
  trace?: DecisionTraceDoc,
  slot?: PendingSlot,
): FieldProposal[] {
  const parsed = traceStep(trace, "ai_allocator_parse");
  const raw = new Map<string, Record<string, unknown>>();
  for (const [key, action] of [
    ["parsed_buys", "BUY"],
    ["parsed_sells", "SELL"],
    ["parsed_trims", "SELL"],
  ]) {
    records(parsed?.[key]).forEach((r) => {
      const id = string(r._proposal_id ?? r.proposal_id);
      if (id) raw.set(id, { ...r, action_type: r.action_type ?? action });
    });
  }
  const result = new Map<string, FieldProposal>();
  for (const r of records(
    traceStep(trace, "ai_allocator_validate")?.validations,
  )) {
    const id = string(r.proposal_id);
    if (!id) continue;
    const original = raw.get(id);
    const changes = Array.isArray(r.modifications) ? r.modifications : [];
    const status =
      r.accepted === true
        ? changes.length
          ? "modified"
          : "passed"
        : r.accepted === false
          ? "rejected"
          : "unverified";
    result.set(id, {
      id,
      ticker: string(r.ticker ?? original?.ticker) || "Malformed proposal",
      action: string(r.action_type ?? original?.action_type),
      shares: finite(r.shares ?? original?.shares),
      price: finite(r.price ?? original?.price),
      status,
      rationale: string(original?.reasoning ?? original?.reason),
      validation:
        string(r.rejection_reason) ||
        (changes.length
          ? changes
              .map((c) => (typeof c === "string" ? c : JSON.stringify(c)))
              .join(" · ")
          : status === "passed"
            ? "Passed the recorded deterministic checks."
            : "No validation reason was stored."),
      inPacket: false,
    });
  }
  for (const [id, r] of raw)
    if (!result.has(id)) {
      result.set(id, {
        id,
        ticker: string(r.ticker) || "Malformed proposal",
        action: string(r.action_type),
        shares: finite(r.shares),
        price: finite(r.price),
        status: "unverified",
        rationale: string(r.reasoning ?? r.reason),
        validation: "No matching validation record.",
        inPacket: false,
      });
    }
  if (slot && slot.pending !== false) {
    const packetRows = [
      ...(slot.approved ?? []),
      ...(slot.modified ?? []),
      ...(slot.vetoed ?? []),
    ];
    for (const row of packetRows) {
      const o = row.original;
      if (!o?.proposal_id) continue;
      const traced = result.get(o.proposal_id);
      const status =
        row.decision === "VETO"
          ? "rejected"
          : row.decision === "MODIFY"
            ? "modified"
            : row.decision === "APPROVE"
              ? "passed"
              : "unverified";
      result.set(o.proposal_id, {
        id: o.proposal_id,
        ticker: o.ticker,
        action: o.action_type,
        shares: finite(row.modified_shares ?? o.shares),
        price: finite(o.price),
        status,
        rationale: traced?.rationale || o.reason || row.ai_reasoning || "",
        validation:
          traced?.validation ||
          (status === "rejected"
            ? row.ai_reasoning
            : status === "modified"
              ? "Modified in the review packet."
              : "Passed validation; awaiting operator review."),
        inPacket: true,
      });
    }
  }
  return [...result.values()];
}

/** The PM's written decision. The provider's thinking summary is short for
 * Anthropic (a few hundred words at most) and is not the decision; the stored
 * response is. Per-trade reasoning comes from fieldProposals. */
export function pmDecision(
  trace: DecisionTraceDoc | undefined,
  slot: PendingSlot | undefined,
  events: FieldEvent[],
): PmDecision {
  let response: Record<string, unknown> = {};
  const raw = string(traceStep(trace, "ai_allocator_call")?.raw_response)
    .trim()
    .replace(/^```(?:json)?\s*|\s*```$/g, "");
  if (raw.startsWith("{")) {
    try {
      response = record(JSON.parse(raw));
    } catch {
      // A malformed response still has its parsed proposals and summary.
      response = {};
    }
  }
  const decided = [...events]
    .reverse()
    .find((e) => e.id.startsWith("pm_decided:"));
  return {
    thesis: (
      string(response.portfolio_thesis) ||
      string(slot?.portfolio_thesis) ||
      string(decided?.payload.thesis)
    ).trim(),
    notes: records(response.decision_notes)
      .map((n) => ({
        subject: string(n.subject).trim(),
        hypothesis: string(n.hypothesis).trim(),
        watch: string(n.watch_condition).trim(),
        invalidation: string(n.invalidation).trim(),
      }))
      .filter((n) => n.subject || n.hypothesis),
  };
}

/** Exact token boundaries avoid AB lighting for ABC or BRK.B lighting for BRK.
 * These are text mentions, not inferred evidence links or model confidence. */
export function mentionedTickers(text: string, known: string[]): string[] {
  const tokens = new Set(
    text.match(/\b[A-Z][A-Z0-9]*(?:[.-][A-Z0-9]+)*\b/g) ?? [],
  );
  return [...new Set(known)].filter((t) => tokens.has(t));
}
export function mentionExcerpt(text: string, ticker: string): string | null {
  const escaped = ticker.replace(/[.*+?^${}()|[\]\\]/g, "\\$&");
  const re = new RegExp(`(^|[^A-Z0-9.-])(${escaped})(?=$|[^A-Z0-9.-])`, "g");
  let last: RegExpExecArray | null = null;
  for (let match = re.exec(text); match; match = re.exec(text)) last = match;
  if (!last) return null;
  const from = Math.max(0, last.index - 110),
    to = Math.min(text.length, last.index + ticker.length + 230);
  return `${from ? "…" : ""}${text.slice(from, to)}${to < text.length ? "…" : ""}`;
}

/** An indicative, conserving mark-to-market projection for the CURRENT packet
 * only. Never reverse old fills against today's book to invent history. */
export function projectBook(
  state: PortfolioState | undefined,
  proposals: FieldProposal[],
  pending: boolean,
): FieldProjection {
  const rows: FieldBookRow[] = (state?.positions ?? []).map((p) => ({
    ticker: p.ticker,
    current: p.market_value,
    proposed: p.market_value,
  }));
  if (state)
    rows.push({ ticker: "CASH", current: state.cash, proposed: state.cash });
  const equity = rows.reduce((s, r) => s + r.current, 0);
  const unavailable = (reason: string): FieldProjection => ({
    rows: rows.map((r) => ({ ...r, proposed: r.current })),
    equity,
    available: false,
    reason,
  });
  if (!state) return unavailable("Book unavailable.");
  if (!pending)
    return unavailable(
      "Current book for reference; historical allocation snapshots are not stored in this trace.",
    );
  const accepted = proposals.filter(
    (p) => p.inPacket && (p.status === "passed" || p.status === "modified"),
  );
  const byTicker = new Map(rows.map((r) => [r.ticker, r]));
  const remaining = new Map(state.positions.map((p) => [p.ticker, p.shares]));
  let cashDelta = 0;
  for (const p of [...accepted].sort(
    (a, b) => Number(a.action === "BUY") - Number(b.action === "BUY"),
  )) {
    if (
      p.shares === null ||
      p.shares < 0 ||
      p.price === null ||
      p.price <= 0 ||
      !["BUY", "SELL"].includes(p.action)
    )
      return unavailable(
        "Projection unavailable: a proposal has incomplete quantities or prices.",
      );
    let row = byTicker.get(p.ticker);
    const held = state.positions.find((h) => h.ticker === p.ticker);
    const mark =
      held && held.shares > 0 ? held.market_value / held.shares : p.price;
    const value = p.shares * mark;
    if (p.action === "SELL") {
      if (!row || p.shares > (remaining.get(p.ticker) ?? 0) + 1e-8)
        return unavailable(
          "Projection unavailable: the current book no longer covers this packet.",
        );
      remaining.set(p.ticker, (remaining.get(p.ticker) ?? 0) - p.shares);
      row.proposed = Math.max(0, row.proposed - value);
      cashDelta += value;
    } else {
      if (!row) {
        row = { ticker: p.ticker, current: 0, proposed: 0 };
        rows.push(row);
        byTicker.set(p.ticker, row);
      }
      row.proposed += value;
      cashDelta -= value;
    }
  }
  const cash = byTicker.get("CASH")!;
  cash.proposed += cashDelta;
  if (
    cash.proposed < -0.01 ||
    rows.some(
      (r) => !Number.isFinite(r.proposed) || !Number.isFinite(r.current),
    )
  )
    return unavailable(
      "Projection unavailable at the current marks; review the packet for details.",
    );
  return {
    rows,
    equity,
    available: true,
    reason:
      "Indicative allocation at current holding marks; new names use proposal prices. Execution revalidates with fresh quotes.",
  };
}
