/** Observatory cast assembly — every named object is real pipeline state.
 *  The original's law (observatory.js:1-8) is preserved: labeled stars ARE real
 *  tickers; mass = real position value; instability = real near-stop losers;
 *  menu, ghosts, funding — all from recorded run data. Light and motion are
 *  presentation; identity and relationships are data. */

import type { PortfolioState, Position, WatchlistCandidate } from "../../lib/types";
import type {
  DecisionTraceDoc,
  FactorEfficacyDoc,
  PendingSlot,
  ProposedAction,
  ReviewedAction,
} from "../lib/types";
import { isHot } from "../lib/derive";
import { num, usd } from "../lib/format";

export interface ObsHolding {
  t: string;
  value: number;
  sector: string;
  pnlPct: number;
  nearStop: boolean;
}
export interface ObsWatch {
  t: string;
  s: number;
  sec: string;
  mc?: number;
}
export interface ObsSell {
  t: string;
  shares: number;
  px: number;
  frac: number;
}
export interface ObsBuy {
  t: string;
  shares: number;
  px: number;
  from: string[];
}
export interface ObsLens {
  name: string;
  ic: string;
  rot: number;
  disarmed?: boolean;
}
export interface ObsTicket {
  act: "BUY" | "SELL" | "REJ-BUY" | "REJ-SELL";
  tk: string;
  terms: string;
  n: string;
  why: string;
}

export interface ObservatoryData {
  pid: string;
  name: string;
  traceShort: string;
  holdings: ObsHolding[];
  bookValue: number;
  cashNow: number;
  cashPct: number;
  watch: ObsWatch[];
  /** True universe size when known (scan stages); null = never invent a number. */
  universeTotal: number | null;
  filteredTotal: number | null;
  sells: ObsSell[];
  buys: ObsBuy[];
  rejected: Array<{ t: string; why: string }>;
  lenses: ObsLens[];
  stream: string;
  ghosts: string[];
  tickets: ObsTicket[];
  thesis: string | null;
  /** True when the batch is pending review — resolve lands on Trade Review. */
  pendingReview: boolean;
  /** True only when this recorded trace has an engine execution step. */
  recordedExecuted: boolean;
  factorIC: Record<string, string>;
}

/** Strip machine blocks from journal prose — the PM's own words only
 *  (port of observatory.js pmText). */
export function pmText(src: string): string {
  const lines = (src || "").split("\n");
  const out: string[] = [];
  let skip = false;
  for (const raw of lines) {
    const l = raw.trim();
    if (l.startsWith("<!--MCR:BEGIN")) {
      skip = true;
      continue;
    }
    if (l.startsWith("<!--MCR:END")) {
      skip = false;
      continue;
    }
    if (skip || l.startsWith("> `[LEDGER") || l.startsWith("# ")) continue;
    out.push(raw.replace(/^## /, "\n§ ").replace(/\*\*/g, ""));
  }
  return out.join("\n").replace(/\n{3,}/g, "\n\n").trim();
}

function icLabel(ic: number | null | undefined): string {
  if (ic == null) return "measured";
  return (ic > 0 ? "+" : "−") + Math.abs(ic).toFixed(3);
}

/** Six factor lenses from the desk's real measured efficacy; an INVERTED factor
 *  is visibly stood down (spec: "momentum visibly stood down — measured inverted"). */
export function buildLenses(efficacy: FactorEfficacyDoc | undefined): {
  lenses: ObsLens[];
  factorIC: Record<string, string>;
} {
  const rots = [0.0, 1.25, 2.5, 3.7, 4.9, 0.6];
  const factors = efficacy?.factors ?? {};
  const names = Object.keys(factors);
  const lenses: ObsLens[] = names.slice(0, 6).map((k, i) => {
    const f = factors[k];
    const inverted = f.verdict === "INVERTED";
    return {
      name: k.replace(/_/g, " ").toUpperCase(),
      ic: icLabel(f.ic_mean) + (inverted ? " · FLOOR SUSPENDED" : ""),
      rot: rots[i % rots.length],
      disarmed: inverted,
    };
  });
  const factorIC: Record<string, string> = {};
  for (const k of names) {
    const f = factors[k];
    factorIC[k.toLowerCase()] = icLabel(f.ic_mean) + (f.verdict === "INVERTED" ? " · inverted" : "");
    // common prose aliases
    if (k === "volatility") factorIC["calmness"] = factorIC[k.toLowerCase()];
    if (k === "volatility") factorIC["calm"] = factorIC[k.toLowerCase()];
    if (k === "value_timing") factorIC["value"] = factorIC[k.toLowerCase()];
    if (k === "momentum") factorIC["momentum"] = factorIC[k.toLowerCase()];
  }
  return { lenses, factorIC };
}

/** Greedy engine-order funding attribution: sells release notional first (engine
 *  sequencing), buys draw from the pool in proposal order. Production has no
 *  structured per-buy funding edge (engine truth) — this pairing IS the cash
 *  sequencing the engine applies, so the beads travel a true path. */
export function fundingPairs(sells: ObsSell[], buys: ObsBuy[]): void {
  let si = 0;
  let remaining = sells.length ? sells[0].shares * sells[0].px : 0;
  for (const b of buys) {
    let need = b.shares * b.px;
    const from: string[] = [];
    while (need > 0 && si < sells.length) {
      if (remaining <= 0) {
        si++;
        if (si >= sells.length) break;
        remaining = sells[si].shares * sells[si].px;
        continue;
      }
      from.push(sells[si].t);
      const take = Math.min(need, remaining);
      need -= take;
      remaining -= take;
    }
    b.from = from.length ? [...new Set(from)] : sells.length ? [sells[0].t] : [];
  }
}

interface PositionWithSector extends Position {
  sector?: string;
}

interface TraceProposal {
  _proposal_id?: string;
  proposal_id?: string;
  ticker?: string;
  action_type?: string;
  shares?: number;
  price?: number;
  stop_loss?: number | null;
  take_profit?: number | null;
  reasoning?: string;
}

interface TraceValidation {
  proposal_id?: string;
  ticker?: string;
  action_type?: string;
  shares?: number;
  price?: number;
  stop_loss?: number | null;
  take_profit?: number | null;
  accepted?: boolean;
  modifications?: unknown[];
  rejection_reason?: string | null;
}

function traceStep(trace: DecisionTraceDoc | undefined, name: string): Record<string, unknown> | undefined {
  return trace?.steps?.find((step) => (step.step_name ?? step.name) === name);
}

function asArray<T>(value: unknown): T[] {
  return Array.isArray(value) ? (value as T[]) : [];
}

function actionFromTrace(
  validation: TraceValidation,
  proposal: TraceProposal | undefined,
): ReviewedAction | null {
  const proposalId = validation.proposal_id ?? proposal?._proposal_id ?? proposal?.proposal_id;
  const ticker = validation.ticker ?? proposal?.ticker;
  const actionType = validation.action_type ?? proposal?.action_type;
  const shares = proposal?.shares ?? validation.shares;
  const price = proposal?.price ?? validation.price;
  if (!proposalId || !ticker || !actionType || shares == null || price == null) return null;

  const original: ProposedAction = {
    proposal_id: proposalId,
    ticker,
    action_type: actionType,
    shares,
    price,
    stop_loss: proposal?.stop_loss ?? validation.stop_loss ?? null,
    take_profit: proposal?.take_profit ?? validation.take_profit ?? null,
    reason: proposal?.reasoning,
  };
  const validatedShares = validation.shares ?? shares;
  const modified = validation.accepted && validatedShares !== shares;
  return {
    original,
    decision: validation.accepted ? (modified ? "MODIFY" : "APPROVE") : "VETO",
    ai_reasoning:
      proposal?.reasoning ??
      validation.rejection_reason ??
      "Validator-rejected — the trace contains no additional rationale.",
    confidence: 0,
    modified_shares: modified ? validatedShares : null,
  };
}

function recordedActions(trace: DecisionTraceDoc | undefined): {
  rows: ReviewedAction[];
  vetoed: ReviewedAction[];
  journalDraft: string;
  totalScored: number | null;
} {
  const parsed = traceStep(trace, "ai_allocator_parse");
  const validated = traceStep(trace, "ai_allocator_validate");
  const scored = traceStep(trace, "watchlist_scoring");
  const proposals = [
    ...asArray<TraceProposal>(parsed?.parsed_buys),
    ...asArray<TraceProposal>(parsed?.parsed_sells),
    ...asArray<TraceProposal>(parsed?.parsed_trims),
  ];
  const byId = new Map(
    proposals
      .map((proposal) => [proposal._proposal_id ?? proposal.proposal_id, proposal] as const)
      .filter((entry): entry is [string, TraceProposal] => typeof entry[0] === "string"),
  );
  const actions = asArray<TraceValidation>(validated?.validations)
    .map((validation) => actionFromTrace(validation, byId.get(validation.proposal_id ?? "")))
    .filter((action): action is ReviewedAction => action != null);
  return {
    rows: actions.filter((action) => action.decision !== "VETO"),
    vetoed: actions.filter((action) => action.decision === "VETO"),
    journalDraft: typeof parsed?.journal_draft === "string" ? parsed.journal_draft : "",
    totalScored: typeof scored?.total_scored === "number" ? scored.total_scored : null,
  };
}

function thesisFromJournal(src: string): string | null {
  const section = src.match(/##\s+Thesis\s+([\s\S]*?)(?:\n##\s|$)/i)?.[1] ?? "";
  const bold = section.match(/\*\*([^*]+)\*\*/)?.[1]?.trim();
  if (!bold) return null;
  return bold.length > 240 ? bold.slice(0, 237).trimEnd() + "…" : bold;
}

/** Assemble the recorded-cycle cast from the pending batch + live book.
 *  With a batch pending review, the current book IS the pre-decision book. */
export function buildCast(args: {
  pid: string;
  name: string;
  state: PortfolioState;
  slot: PendingSlot | undefined;
  watchlist: WatchlistCandidate[];
  efficacy: FactorEfficacyDoc | undefined;
  journalContent: string;
  universeTotal: number | null;
  filteredTotal: number | null;
  prevCandidates: string[];
  trace?: DecisionTraceDoc;
}): ObservatoryData {
  const { pid, name, state, slot, watchlist, efficacy, journalContent, trace } = args;
  const positions = (state.positions ?? []) as PositionWithSector[];
  let holdings: ObsHolding[] = positions
    .map((p) => ({
      t: p.ticker,
      value: p.market_value,
      sector: p.sector ?? "",
      pnlPct: p.unrealized_pnl_pct,
      nearStop: isHot(p),
    }))
    .sort((a, b) => b.value - a.value);
  let cashNow = state.cash;
  const preDecisionShares = new Map(positions.map((p) => [p.ticker, p.shares]));
  const transactions = !slot ? (trace?.execute_step?.transactions_written ?? []) : [];

  // A completed trace is replayed against the book that existed when the PM
  // deliberated. Reverse the trace's own fills using their recorded quantities
  // and prices; this is explicitly approximate mark reconstruction, never an
  // invented historical quote.
  if (transactions.length) {
    const byTicker = new Map(holdings.map((holding) => [holding.t, { ...holding }]));
    for (const txn of transactions) {
      const action = txn.action.toUpperCase();
      const current = byTicker.get(txn.ticker);
      const currentShares = preDecisionShares.get(txn.ticker) ?? 0;
      if (action === "BUY") {
        cashNow += txn.shares * txn.price;
        const beforeShares = Math.max(0, currentShares - txn.shares);
        preDecisionShares.set(txn.ticker, beforeShares);
        if (!current || beforeShares === 0) {
          byTicker.delete(txn.ticker);
        } else {
          current.value *= beforeShares / Math.max(currentShares, 1);
        }
      } else if (action === "SELL") {
        cashNow -= txn.shares * txn.price;
        const beforeShares = currentShares + txn.shares;
        preDecisionShares.set(txn.ticker, beforeShares);
        if (current) {
          current.value += txn.shares * txn.price;
        } else {
          byTicker.set(txn.ticker, {
            t: txn.ticker,
            value: txn.shares * txn.price,
            sector: "",
            pnlPct: 0,
            nearStop: false,
          });
        }
      }
    }
    holdings = [...byTicker.values()].sort((a, b) => b.value - a.value);
  }
  const bookValue = holdings.reduce((s, h) => s + h.value, 0);

  const heldSet = new Set(holdings.map((h) => h.t));
  const watch: ObsWatch[] = [];
  const seen = new Set<string>();
  for (const w of watchlist) {
    if (!w.ticker || seen.has(w.ticker) || heldSet.has(w.ticker)) continue; // dedupe: held names stay holdings
    seen.add(w.ticker);
    watch.push({ t: w.ticker, s: w.score, sec: w.sector });
  }

  const recorded = recordedActions(trace);
  const streamSource = slot
    ? (slot.pending_journal?.draft ?? recorded.journalDraft)
    : (recorded.journalDraft || journalContent);
  const rows: ReviewedAction[] = slot
    ? [...(slot.approved ?? []), ...(slot.modified ?? [])]
    : recorded.rows;
  const validatorRejected = slot?.vetoed ?? recorded.vetoed;
  const sharesHeld = preDecisionShares;
  const sells: ObsSell[] = rows
    .filter((r) => r.original.action_type === "SELL")
    .map((r) => {
      const shares = r.modified_shares ?? r.original.shares;
      const held = sharesHeld.get(r.original.ticker) ?? shares;
      return {
        t: r.original.ticker,
        shares,
        px: r.original.price,
        frac: held > 0 ? Math.min(1, shares / held) : 1,
      };
    });
  const buys: ObsBuy[] = rows
    .filter((r) => r.original.action_type === "BUY")
    .map((r) => ({
      t: r.original.ticker,
      shares: r.modified_shares ?? r.original.shares,
      px: r.original.price,
      from: [],
    }));
  fundingPairs(sells, buys);

  const rejected = validatorRejected.map((v) => ({
    t: v.original.ticker + (v.original.action_type === "SELL" ? "·SELL" : ""),
    why: (v.ai_reasoning || "validator-rejected").slice(0, 40),
  }));

  const { lenses, factorIC } = buildLenses(efficacy);

  const tickets: ObsTicket[] = [
    ...rows.map((r): ObsTicket => {
      const o = r.original;
      const shares = r.modified_shares ?? o.shares;
      return {
        act: o.action_type === "BUY" ? "BUY" : "SELL",
        tk: o.ticker,
        terms: `${num(shares)} @ ${usd(o.price, { cents: true })}`,
        n: usd(shares * o.price, { compact: true }),
        why: r.ai_reasoning || "No stored rationale for this line.",
      };
    }),
    ...validatorRejected.map((v): ObsTicket => ({
      act: v.original.action_type === "BUY" ? "REJ-BUY" : "REJ-SELL",
      tk: v.original.ticker,
      terms: `${num(v.original.shares)} @ ${usd(v.original.price, { cents: true })}`,
      n: "—",
      why: (v.ai_reasoning || "Validator-rejected — never reached you.") + " Kept on record with its proposal ID.",
    })),
  ];

  const ghosts = args.prevCandidates
    .filter((t) => !heldSet.has(t) && !seen.has(t))
    .slice(0, 140);

  return {
    pid,
    name,
    traceShort: (slot?.trace_id ?? trace?.trace_id)?.slice(-4) ?? "—",
    holdings,
    bookValue,
    cashNow,
    cashPct: bookValue + cashNow ? (cashNow / (bookValue + cashNow)) * 100 : 0,
    watch,
    universeTotal: args.universeTotal,
    filteredTotal:
      args.filteredTotal ??
      recorded.totalScored ??
      (watch.length ? watch.length + holdings.length : null),
    sells,
    buys,
    rejected,
    lenses,
    stream: pmText(streamSource),
    ghosts,
    tickets,
    thesis: slot?.portfolio_thesis ?? thesisFromJournal(streamSource),
    pendingReview: !!slot && rows.length > 0,
    recordedExecuted: transactions.length > 0,
    factorIC,
  };
}
