/** The Lens's truth: what a progress document says, and what the screen should
 *  say about it at any moment. No drawing here, and nothing invented: words and
 *  events come from the document. In a live run time is the run's own clock. Only a
 *  finished run replays, and only its pacing is chosen here (replayClock). */

import type { AnalyzeProgressDoc, AnalyzeStage } from "../../../lib/api";
import { prettyModel } from "../../lib/derive";
import type { DecisionTraceDoc, PendingSlot } from "../../lib/types";

export type TradeState = "proposed" | "checking" | "passed" | "modified" | "rejected";

export interface LensTrade {
  ticker: string;
  side: "buy" | "sell";
  shares: number;
  price: number;
  stop: number | null;
  target: number | null;
  sector: string;
  rank: number | null;
  score: number | null;
  reason: string;
  reasonFull: string;
  cite: string;
  state: TradeState;
  rejection: string | null;
  /** Where in the writing this trade appears, 0 to 1. */
  off: number;
}

export interface LensNote {
  subject: string;
  hypothesis: string;
  invalidation: string;
  tickers: string[];
  off: number;
}

export type LensFacts = Record<string, { ind: string; pm: number | null; eg: number | null; q: number | null; vt: number | null; vol: number | null; calm: number | null }>;

export interface LensRun {
  universe: number | null;
  candidates: number;
  depth: number;
  cast: [string, number, string][];
  held: string[];
  flagged: string[];
  cash0: number;
  equity: number;
  trades: LensTrade[];
  thinking: string;
  thoughts: [string, number][];
  thesis: string;
  thesisOff: number;
  notes: LensNote[];
  facts: LensFacts;
  events: Record<string, number>;
  eventTimes: number[];
  status: "running" | "complete" | "failed" | "idle";
  stopped: boolean;
  error: string | null;
  model: string;
  regime: string | null;
  macro: [string, string][];
  promptChars: number;
  callSeconds: number;
  prevNew: number | null;
  live: boolean;
  fl: number;
  counters: AnalyzeProgressDoc["counters"];
}

export type LensStage = "book" | "discovery" | "pm" | "validation" | "review";

export interface LensCaption {
  lead: string | null;
  text: string;
  caret: boolean;
  /** Tickers to mark in the text. */
  names: string[];
  review: boolean;
}

export interface PipelineCell {
  name: string;
  value: string;
  unit: string;
  time: string;
  width: number;
}

export interface LensFrame {
  stage: LensStage;
  stopped: boolean;
  title: string;
  caption: LensCaption;
  litCount: number;
  namedCount: number;
  focusName: string | null;
  pickIndex: number;
  pipeline: PipelineCell[];
  /** Index of the pipeline cell in progress. */
  pipelineAt: number;
  cash: number;
  invested: number;
}

export interface LensClock {
  fl: number;
  books: number;
  scanScored: number;
  scored: number;
  stopsChecked: number;
  t0: number;
  callEnd: number;
  decided: number;
  done: number;
  end: number;
  thesisAt: number;
  thinkEnd: number;
  thoughts: [string, number, number][];
  planAt(i: number): number;
  noteAt(i: number): number;
  arriveAt(i: number): number;
  passAt(i: number): number;
  litFrac(t: number): number;
}

const clamp01 = (x: number) => Math.max(0, Math.min(1, x));
export const ease = (x: number) => {
  const p = clamp01(x);
  return p * p * (3 - 2 * p);
};
const num = (v: unknown): number | null => (typeof v === "number" && Number.isFinite(v) ? v : null);
const str = (v: unknown): string => (typeof v === "string" ? v : "");
export const clock = (s: number) => `${Math.floor(s / 60)}:${String(Math.floor(s % 60)).padStart(2, "0")}`;

const STOP_WORDS = new Set(
  "AI ROE PE SMA VIX WTI USD ETF CEO EPS FCF THE AND ALL HOLD BUY SELL NOT ONE TOP IT ON ARE OR IS AN AT BE GO SO NOW NEW OUT CASH DNA JSON NO US UP FOR ROIC YOY QOQ GDP CPI FED ATR RSI MACD EV IPO LNG OK II III SPY TTM OTC NAV AUM DXY REIT".split(" "),
);

/** Stocks named in text: a word in tickers' shape, on the board, and not a word
 *  that only looks like a ticker unless the PM actually traded it. */
export function namedTickers(text: string, keep: Set<string>, always: Set<string>): [string, number][] {
  const out: [string, number][] = [];
  const seen = new Set<string>();
  for (const m of (text || "").matchAll(/\b[A-Z][A-Z.-]{0,5}\b/g)) {
    const k = m[0];
    if (seen.has(k) || !keep.has(k) || (STOP_WORDS.has(k) && !always.has(k))) continue;
    seen.add(k);
    out.push([k, (m.index ?? 0) / Math.max(1, text.length)]);
  }
  return out;
}

function firstSentences(text: string, n: number): string {
  return (text || "").trim().split(/(?<=[.!?])\s+/).slice(0, n).join(" ");
}

function unescape(raw: string): string {
  return raw.replace(/\\(["\\/])/g, "$1").replace(/\\n/g, " ").replace(/\\u([0-9a-fA-F]{4})/g, (_, h) => String.fromCharCode(parseInt(h, 16))).replace(/\\$/, "");
}

function readString(chunk: string, key: string): string {
  const m = new RegExp(`"${key}"\\s*:\\s*"((?:[^"\\\\]|\\\\.)*)`).exec(chunk);
  return m ? unescape(m[1]) : "";
}

function readNumber(chunk: string, key: string): number | null {
  const m = new RegExp(`"${key}"\\s*:\\s*(-?[\\d.]+)`).exec(chunk);
  return m ? Number(m[1]) : null;
}

export interface ParsedPlan {
  trades: { ticker: string; side: "buy" | "sell"; shares: number; price: number; stop: number | null; target: number | null; reasonFull: string; off: number; cite: string }[];
  thesis: string;
  thesisOff: number | null;
  notes: { subject: string; hypothesis: string; invalidation: string; off: number }[];
}

/** Read the plan as written so far. It is usually incomplete JSON, so this reads
 *  field by field. A ticker counts once its value has closed. */
export function parsePlanText(text: string): ParsedPlan {
  const out: ParsedPlan = { trades: [], thesis: "", thesisOff: null, notes: [] };
  if (!text) return out;
  const len = Math.max(1, text.length);
  const sellsAt = text.search(/"sells"\s*:/);
  const hits = [...text.matchAll(/"ticker"\s*:\s*"([^"]+)"/g)];
  const notesAt = text.search(/"decision_notes"\s*:/);
  const thesisAt = text.search(/"portfolio_thesis"\s*:/);
  const bound = [notesAt, thesisAt].filter((v) => v >= 0);
  hits.forEach((m, i) => {
    const at = m.index ?? 0;
    if (notesAt >= 0 && at > notesAt) return;
    const next = hits[i + 1]?.index ?? bound.filter((v) => v > at).sort((a, b) => a - b)[0] ?? text.length;
    const chunk = text.slice(at, next);
    const citations = [...chunk.matchAll(/"field"\s*:\s*"([^"]+)"\s*,\s*"value"\s*:\s*(-?[\d.]+)/g)];
    out.trades.push({
      ticker: m[1],
      side: sellsAt >= 0 && at > sellsAt ? "sell" : "buy",
      shares: readNumber(chunk, "shares") ?? 0,
      price: readNumber(chunk, "price") ?? 0,
      stop: readNumber(chunk, "stop_loss"),
      target: readNumber(chunk, "take_profit"),
      reasonFull: readString(chunk, "reasoning"),
      off: at / len,
      cite: citations.map((c) => `${c[1].replace(/_/g, " ")} ${Math.round(Number(c[2]) * 100) / 100}`).join(", "),
    });
  });
  if (thesisAt >= 0) {
    out.thesis = readString(text.slice(thesisAt), "portfolio_thesis");
    out.thesisOff = thesisAt / len;
  }
  if (notesAt >= 0) {
    const notes = [...text.slice(notesAt).matchAll(/"subject"\s*:/g)];
    notes.forEach((m, i) => {
      const at = notesAt + (m.index ?? 0);
      const chunk = text.slice(at, i + 1 < notes.length ? notesAt + (notes[i + 1].index ?? 0) : text.length);
      out.notes.push({ subject: readString(chunk, "subject"), hypothesis: readString(chunk, "hypothesis"), invalidation: readString(chunk, "invalidation"), off: at / len });
    });
  }
  return out;
}

/** Thinking takes the first stretch of the PM's time in a replay; the writing the rest. */
const THINK_SHARE = 0.3;
const remap = (f: number) => THINK_SHARE + (1 - THINK_SHARE) * f;
const stageOf = (stages: AnalyzeStage[], name: string) => stages.find((s) => s.name === name);

export function buildRun(doc: AnalyzeProgressDoc, trace?: DecisionTraceDoc, packet?: PendingSlot, opts: { universe?: number | null } = {}): LensRun {
  const stages = doc.stages ?? [];
  const pay = (name: string): Record<string, unknown> => stageOf(stages, name)?.payload ?? {};
  const events: Record<string, number> = {};
  for (const s of stages) if (events[s.name] == null) events[s.name] = s.at_ms / 1000;
  const castRaw = (pay("scored").cast as { t: string; s: number; sec?: string }[] | undefined) ?? [];
  const cast: [string, number, string][] = castRaw.map((c) => [c.t, c.s, c.sec ?? ""]);
  const rank = new Map(cast.map((c, i) => [c[0], i + 1]));
  const score = new Map(cast.map((c) => [c[0], c[1]]));
  const sector = new Map(cast.map((c) => [c[0], c[2]]));
  const candidates = num(pay("scored").candidates) ?? cast.length;

  // The plan: as recorded in the trace if there is one, else as streamed.
  const steps = trace?.steps ?? [];
  const stepOf = (name: string) => steps.find((s) => (s.step_name ?? s.name) === name);
  const rawResponse = str(stepOf("ai_allocator_call")?.raw_response);
  const planned = parsePlanText(rawResponse || str(doc.plan_text));

  // Facts: the live feed sends them; older runs keep them only in the saved prompt.
  const brief = pay("brief_ready");
  const facts: LensFacts = {};
  const macro: [string, string][] = [];
  if (brief.facts) Object.assign(facts, brief.facts as LensFacts);
  if (Array.isArray(brief.macro)) macro.push(...(brief.macro as [string, string][]));
  const promptText = str(stepOf("ai_allocator_prompt")?.prompt_text);
  if (promptText) {
    for (const m of promptText.matchAll(/\n {2}([A-Z][A-Z.-]{0,5}): decision price[\s\S]*?typed_facts: (\{.*?\})(?=\n)/g)) {
      try {
        const f = JSON.parse(m[2]) as Record<string, unknown>;
        facts[m[1]] = { ind: str(f.industry), pm: num(f.price_momentum), eg: num(f.earnings_growth_score), q: num(f.quality_score), vt: num(f.value_timing), vol: num(f.volume_score), calm: num(f.volatility_score) };
      } catch {
        // A line that does not parse is simply not shown.
      }
    }
    const line = /INDICATORS: ([^\n]+)/.exec(promptText);
    if (line && !macro.length) {
      for (const m of line[1].matchAll(/(WTI Crude|Brent|VIX|US 10Y) \$([\d.,]+)/g)) {
        macro.push([m[1], m[1] === "US 10Y" ? `${m[2]}%` : m[1] === "VIX" ? m[2] : `$${m[2]}`]);
      }
    }
  }
  const presented = num(brief.presented);
  const factCount = Object.keys(facts).length;
  const depth = presented ?? (factCount ? factCount : Math.min(50, candidates, cast.length));

  // Final outcomes, when the run has reached them.
  const finished = !!stageOf(stages, "done");
  type Action = { ticker: string; type: string; shares: number; price: number; stop?: number; target?: number; bucket?: string };
  const actions = (pay("done").actions as Action[] | undefined) ?? [];
  const actionOf = new Map(actions.map((a) => [a.ticker, a]));
  const vetoes = new Map<string, string>();
  for (const v of packet?.vetoed ?? []) vetoes.set(v.original.ticker, v.ai_reasoning);
  const finalState = (bucket: string | undefined, ticker: string): TradeState => {
    if (!finished) return "proposed";
    if (bucket === "modified") return "modified";
    if (bucket === "approved") return "passed";
    return vetoes.has(ticker) || !actionOf.has(ticker) ? "rejected" : "passed";
  };
  const trades: LensTrade[] = planned.trades.map((p) => {
    const a = actionOf.get(p.ticker);
    return {
      ticker: p.ticker,
      side: p.side,
      shares: a?.shares ?? p.shares,
      price: a?.price ?? p.price,
      stop: p.side === "sell" ? null : (a?.stop ?? p.stop),
      target: p.side === "sell" ? null : (a?.target ?? p.target),
      sector: sector.get(p.ticker) ?? "",
      rank: rank.get(p.ticker) ?? null,
      score: score.get(p.ticker) ?? null,
      reason: firstSentences(p.reasonFull, 1),
      reasonFull: p.reasonFull,
      cite: p.cite,
      state: finalState(a?.bucket, p.ticker),
      rejection: vetoes.get(p.ticker) ?? null,
      off: remap(p.off),
    };
  });
  const missing = actions.filter((a) => (a.bucket === "approved" || a.bucket === "modified") && !planned.trades.some((p) => p.ticker === a.ticker));
  missing.forEach((a, i) => {
    const buy = a.type.toUpperCase() === "BUY";
    trades.push({
      ticker: a.ticker,
      side: buy ? "buy" : "sell",
      shares: a.shares,
      price: a.price,
      stop: buy ? (a.stop ?? null) : null,
      target: buy ? (a.target ?? null) : null,
      sector: sector.get(a.ticker) ?? "",
      rank: rank.get(a.ticker) ?? null,
      score: score.get(a.ticker) ?? null,
      reason: "",
      reasonFull: "",
      cite: "",
      state: finalState(a.bucket, a.ticker),
      rejection: null,
      off: remap((0.72 * i) / Math.max(1, missing.length)),
    });
  });

  // The thesis and the PM's notes.
  let thesis = planned.thesis || str(pay("pm_decided").thesis) || str(packet?.portfolio_thesis);
  const cut = thesis.lastIndexOf(". ");
  if (!planned.thesis && cut > 40 && !thesis.endsWith(".")) thesis = thesis.slice(0, cut + 1);
  const tradedNames = new Set(trades.map((t) => t.ticker));
  const held = (pay("books_loaded").held as string[] | undefined) ?? [];
  const keep = new Set([...cast.slice(0, depth).map((c) => c[0]), ...tradedNames, ...held]);
  const notes: LensNote[] = planned.notes.map((n) => ({
    subject: n.subject,
    hypothesis: n.hypothesis,
    invalidation: n.invalidation,
    tickers: namedTickers(`${n.subject} ${n.hypothesis} ${n.invalidation}`, tradedNames, tradedNames).map((x) => x[0]),
    off: remap(n.off),
  }));

  const universe = num(pay("scan_universe").tickers) ?? opts.universe ?? null;
  const previous = doc.previous?.candidates;
  const callFromTrace = num(stepOf("ai_allocator_call")?.duration_ms);
  const callSeconds = callFromTrace != null ? callFromTrace / 1000 : Math.max(0.1, (events.pm_decided ?? (doc.elapsed_ms ?? 0) / 1000) - (events.pm_reading ?? 0));
  const stopped = doc.status === "failed" || !!doc.orphaned;
  const failedStage = stageOf(stages, "failed");
  return {
    universe,
    candidates,
    depth,
    cast,
    held,
    flagged: (pay("stops_checked").tickers as string[] | undefined) ?? [],
    cash0: num(pay("books_loaded").cash) ?? 0,
    equity: num(pay("books_loaded").equity) ?? num(pay("books_loaded").cash) ?? 0,
    trades,
    thinking: (doc.thinking ?? "").replace(/\*\*/g, "").replace(/\s+/g, " ").trim(),
    thoughts: namedTickers(doc.thinking ?? "", keep, tradedNames),
    thesis,
    thesisOff: planned.thesisOff != null ? remap(planned.thesisOff) : remap(0.76),
    notes,
    facts,
    events,
    eventTimes: stages.map((s) => s.at_ms / 1000),
    status: doc.status,
    stopped,
    error: str(failedStage?.payload?.error) || null,
    model: prettyModel(str(pay("pm_reading").model) || null),
    regime: str(brief.regime) || str(stepOf("regime_detection")?.regime) || null,
    macro,
    promptChars: num(pay("pm_reading").prompt_chars) ?? 0,
    callSeconds,
    prevNew: previous ? cast.slice(0, depth).filter((c) => !previous.includes(c[0])).length : null,
    live: doc.status === "running" && !stopped,
    // Replay beats scale with how long the PM really took.
    fl: Math.max(1, callSeconds / 23.56),
    counters: doc.counters,
  };
}

export function isFallbackRun(trace: DecisionTraceDoc | undefined, packet: PendingSlot | undefined): boolean {
  const steps = trace?.steps ?? [];
  return steps.some((step) => (step.step_name ?? step.name) === "ai_allocator_fallback") || String(packet?.ai_mode ?? "").includes("fallback");
}

const at = (run: LensRun, name: string) => run.events[name] ?? Infinity;

/** The pacing of a finished run. */
export function replayClock(run: LensRun): LensClock {
  const t0 = at(run, "pm_reading");
  const call = run.callSeconds;
  const tOf = (f: number) => t0 + f * call;
  // A run that never reached the PM (a fallback) has trades but no writing to place them in.
  const planAt = (i: number) => (t0 === Infinity ? at(run, "done") : tOf(run.trades[i]?.off ?? 1));
  const thinkEnd = run.trades.length ? planAt(0) : tOf(run.thesisOff);
  const done = at(run, "done");
  const fl = run.fl;
  // Text often names several stocks at once, so each gets a beat in turn.
  const n = run.thoughts.length;
  const beat = n ? Math.min(1.5 * fl, (thinkEnd - t0) / (n + 1)) : 0;
  let prev = -1e9;
  const thoughts: [string, number, number][] = run.thoughts.map((x) => {
    const when = Math.max(t0 + x[1] * (thinkEnd - t0), prev + beat);
    prev = when;
    return [x[0], Math.min(when, thinkEnd - beat * 0.5), beat];
  });
  const scored = at(run, "scored");
  const briefStart = scored + Math.min(7, (t0 - scored) * 0.3);
  return {
    fl,
    books: at(run, "books_loaded"),
    scanScored: at(run, "scan_scored"),
    scored,
    stopsChecked: at(run, "stops_checked"),
    t0,
    callEnd: t0 + call,
    decided: at(run, "pm_decided"),
    done,
    end: done + run.trades.length * 2.4 + 16,
    thesisAt: t0 === Infinity ? done : tOf(run.thesisOff),
    thinkEnd,
    thoughts,
    planAt,
    noteAt: (i) => tOf(run.notes[i]?.off ?? 1),
    arriveAt: (i) => planAt(i) + 1.6 * fl,
    passAt: (i) => done + i * 1.15,
    litFrac: (t) => (t < briefStart ? 0 : t >= t0 ? 1 : clamp01((t - briefStart) / Math.max(0.001, t0 - briefStart))),
  };
}

/** How fast a finished run replays at this point. The waits shrink; every written
 *  beat gets long enough to read. */
export function speedAt(run: LensRun, t: number, c: LensClock = replayClock(run)): number {
  return Math.min(60, pace(run, t, c));
}

function pace(run: LensRun, t: number, c: LensClock): number {
  const fl = run.fl;
  const beats: [number, number][] = [];
  run.trades.forEach((_, i) => beats.push([c.planAt(i), 4.5]));
  beats.push([c.thesisAt, 6]);
  run.notes.forEach((_, i) => beats.push([c.noteAt(i), 3.5]));
  beats.sort((a, b) => a[0] - b[0]);
  for (let i = 0; i < beats.length; i++) {
    const a = beats[i][0],
      b = i + 1 < beats.length ? beats[i + 1][0] : c.callEnd;
    if (t >= a && t < b) return Math.min(0.62 * fl, (b - a) / beats[i][1]);
  }
  if (t < c.scored - 1) return Math.max(2, c.scored / 8);
  if (t < c.scored + 9) return 1.1;
  if (t < c.t0 - 1) return Math.max(2, (c.t0 - c.scored) / 9);
  if (t < c.callEnd + fl) return 0.62 * fl;
  if (t < c.decided) return Math.max(2, (c.decided - c.t0 - run.callSeconds) / 3);
  if (t < c.done) return Math.max(2, (c.done - c.decided) / 7);
  if (run.trades.length && t < c.passAt(run.trades.length - 1) + 3) return 1.3;
  return 12;
}

/** The clock of a live run. Time is the run's own; words land when they land. Each
 *  newly seen name still gets a readable moment, by queueing, and nothing the first
 *  look finds is replayed: it is simply already there. */
export class LiveClock implements LensClock {
  fl = 2;
  books = Infinity;
  scanScored = Infinity;
  scored = Infinity;
  stopsChecked = Infinity;
  t0 = Infinity;
  callEnd = Infinity;
  decided = Infinity;
  done = Infinity;
  end = Infinity;
  thesisAt = Infinity;
  thinkEnd = Infinity;
  thoughts: [string, number, number][] = [];
  private plan = new Map<string, number>();
  private order: string[] = [];
  private notesAt: number[] = [];
  private lastBeat = -Infinity;
  private seen = false;
  private tradeCount = 0;

  planAt(i: number) {
    const k = this.order[i];
    return k == null ? Infinity : (this.plan.get(k) ?? Infinity);
  }
  noteAt(i: number) {
    return this.notesAt[i] ?? Infinity;
  }
  arriveAt(i: number) {
    return this.planAt(i) + 1.6 * this.fl;
  }
  passAt(i: number) {
    return this.done + i * 1.15;
  }
  litFrac(t: number) {
    return t >= this.t0 ? clamp01((t - this.t0) / 1.5) : 0;
  }

  clone(): LiveClock {
    const c = new LiveClock();
    Object.assign(c, this, { plan: new Map(this.plan), order: [...this.order], notesAt: [...this.notesAt], thoughts: [...this.thoughts] });
    return c;
  }

  /** The next document is shown as already there, with no queue: the tab was hidden. */
  skipQueue() {
    this.seen = false;
  }

  /** Called on each new document. `t` is seconds into the run. */
  observe(run: LensRun, t: number) {
    const first = !this.seen;
    this.seen = true;
    this.books = at(run, "books_loaded");
    this.scanScored = at(run, "scan_scored");
    this.scored = at(run, "scored");
    this.stopsChecked = at(run, "stops_checked");
    this.t0 = at(run, "pm_reading");
    this.decided = at(run, "pm_decided");
    this.callEnd = this.decided;
    this.done = at(run, "done");
    this.end = this.done === Infinity ? Infinity : this.done + run.trades.length * 2.4 + 16;
    // On first look everything already written is simply there.
    const place = (beat: number) => {
      if (first) return -1e6;
      const when = Math.max(t, this.lastBeat + beat);
      this.lastBeat = when;
      return when;
    };
    for (const [k] of run.thoughts) {
      if (!this.thoughts.some((x) => x[0] === k)) this.thoughts.push([k, place(1.5), 1.5]);
    }
    run.trades.forEach((tr) => {
      if (!this.plan.has(tr.ticker)) {
        this.plan.set(tr.ticker, place(4.5));
        this.order.push(tr.ticker);
      }
    });
    this.tradeCount = run.trades.length;
    if (this.thinkEnd === Infinity && (this.tradeCount || run.thesis)) this.thinkEnd = this.tradeCount ? this.planAt(0) : place(0);
    if (this.thesisAt === Infinity && run.thesis && run.status === "running" && run.thesisOff < 1 && run.trades.length) this.thesisAt = place(6);
    while (this.notesAt.length < run.notes.length) this.notesAt.push(place(3.5));
  }
}

export interface LensMoment {
  pick: number;
  note: LensNote | null;
  thesis: boolean;
  pass: number;
  thinking: boolean;
  thought: string | null;
}

export function momentAt(run: LensRun, t: number, c: LensClock): LensMoment {
  let pick = -1;
  run.trades.forEach((_, i) => {
    if (t >= c.planAt(i) && t < c.thesisAt && t < c.decided) pick = i;
  });
  let note: LensNote | null = null;
  run.notes.forEach((n, i) => {
    if (t >= c.noteAt(i) && t < c.callEnd + 1.2 * c.fl) note = n;
  });
  const firstNote = run.notes.length ? c.noteAt(0) : c.callEnd + 0.6;
  const thesis = t >= c.thesisAt && t < firstNote;
  let pass = -1;
  run.trades.forEach((_, i) => {
    if (t >= c.passAt(i) && t < c.passAt(i) + 2.4) pass = i;
  });
  const thinking = t >= c.t0 && t < Math.min(c.thinkEnd, c.decided);
  let thought: string | null = null;
  if (thinking) {
    for (const x of c.thoughts) if (t >= x[1] && t < x[1] + x[2] * 1.15) thought = x[0];
  }
  return { pick, note, thesis, pass, thinking, thought };
}

/** From the end backward, so a run that skipped a stage still reaches its finish. */
export const stageAt = (c: LensClock, t: number): LensStage =>
  t >= c.done ? "review" : t >= c.decided ? "validation" : t >= c.t0 ? "pm" : t >= c.scored ? "discovery" : "book";

const isLanded = (trade: LensTrade) => trade.state !== "rejected";
const value = (trade: LensTrade) => trade.shares * trade.price;

/** Cash once the trades that have landed are counted. A rejected trade never counts. */
export function cashAt(run: LensRun, t: number, c: LensClock): number {
  return run.trades.reduce((sum, trade, i) => {
    if (!isLanded(trade)) return sum;
    const landed = ease((t - c.arriveAt(i)) / 1.1);
    return sum + (trade.side === "buy" ? -1 : 1) * value(trade) * landed;
  }, run.cash0);
}

/** New trades added up: what they lose if every stop hits and gain if every target hits. */
export function planRisk(trades: LensTrade[]): { down: number; up: number } {
  const buys = trades.filter((t) => t.side === "buy" && t.state !== "rejected" && t.stop != null && t.target != null);
  return {
    down: -Math.round(buys.reduce((a, t) => a + t.shares * (t.price - (t.stop as number)), 0)),
    up: Math.round(buys.reduce((a, t) => a + t.shares * ((t.target as number) - t.price), 0)),
  };
}

function titleAt(run: LensRun, t: number, c: LensClock, q: LensMoment): string {
  if (run.stopped) return "This run stopped";
  const stage = stageAt(c, t);
  if (stage === "book") {
    if (t < c.scanScored && c.scanScored !== Infinity) return "Scanning the market";
    return t < c.books ? "Loading the book" : "Scoring the market";
  }
  if (stage === "discovery") {
    if (!run.candidates) return "No new stocks in this run";
    const briefed = t >= c.scored + Math.min(7, (c.t0 - c.scored) * 0.3);
    if (!briefed) return `${run.candidates} made the board`;
    return run.depth >= run.candidates ? `All ${run.candidates} go into the PM’s brief` : `The top ${run.depth} of ${run.candidates} go into the PM’s brief`;
  }
  if (stage === "pm") {
    if (q.thinking) return "The PM is thinking";
    return t < c.callEnd ? "The PM is choosing" : "The PM has chosen";
  }
  if (stage === "validation") return "Checking every trade against the limits";
  const n = run.trades.length;
  if (n && t < c.passAt(n - 1) + 1) return "Results from the limits";
  const landed = run.trades.filter(isLanded).length;
  if (!n) return "No trades this run";
  return landed === n ? `${n} trade${n === 1 ? "" : "s"} ready for you` : `${landed} of ${n} trades ready for you`;
}

function typedTo(s: string, a: number, b: number, t: number): { text: string; caret: boolean } {
  const n = Math.round(clamp01((t - a) / Math.max(0.001, b - a)) * s.length);
  return { text: s.slice(0, n), caret: n < s.length };
}

const plainCaption = (text: string, review = false): LensCaption => ({ lead: null, text, caret: false, names: [], review });

function captionAt(run: LensRun, t: number, c: LensClock, q: LensMoment): LensCaption {
  if (run.stopped) return plainCaption(run.error ? `It stopped with this error: ${run.error}` : "The process running it ended without reporting back.");
  const names = run.thoughts.map((x) => x[0]);
  if (q.thinking) {
    if (!run.thinking) return plainCaption(`${run.model} is reading a ${run.promptChars.toLocaleString("en-US")}-character brief.`);
    const end = run.live ? run.thinking.length : Math.round(clamp01((t - c.t0) / Math.max(0.001, c.thinkEnd - c.t0)) * run.thinking.length);
    let start = Math.max(0, end - 140);
    if (start > 0) {
      const sp = run.thinking.indexOf(" ", start);
      if (sp > 0 && sp < end) start = sp + 1;
    }
    return { lead: null, text: `${start > 0 ? "…" : ""}${run.thinking.slice(start, end)}`, caret: true, names, review: false };
  }
  if (q.pick >= 0) {
    const i = q.pick;
    const trade = run.trades[i];
    const next = i + 1 < run.trades.length ? c.planAt(i + 1) : c.thesisAt;
    const a = c.planAt(i);
    const fallback = `${trade.shares.toLocaleString("en-US")} at $${trade.price.toFixed(2)}${trade.stop != null && trade.target != null ? `, stop $${trade.stop.toFixed(2)}, target $${trade.target.toFixed(2)}` : ""}.`;
    const body = trade.reason || fallback;
    // Finish by half the beat, then hold so it can be read. Live, the next beat is unknown.
    const typed = next === Infinity ? typedTo(body, a, a + 2.2, t) : typedTo(body, a, a + (next - a) * 0.5, t);
    return { lead: `${trade.side === "buy" ? "Buy" : "Sell"} ${trade.ticker}.`, ...typed, names: [], review: false };
  }
  if (q.thesis) {
    const first = firstSentences(run.thesis, 2);
    const end = run.notes.length ? c.noteAt(0) : c.callEnd;
    return { lead: null, ...typedTo(first, c.thesisAt, c.thesisAt + (end - c.thesisAt) * 0.6, t), names: [], review: false };
  }
  if (q.note) {
    const n = q.note;
    const i = run.notes.indexOf(n);
    const end = i + 1 < run.notes.length ? c.noteAt(i + 1) : c.callEnd;
    const a = c.noteAt(i);
    return { lead: `${n.subject}.`, ...typedTo(n.invalidation ? `Wrong if: ${n.invalidation}` : n.hypothesis, a, a + (end - a) * 0.6, t), names: [], review: false };
  }
  const stage = stageAt(c, t);
  const n = run.trades.length;
  if (stage === "review" && (!n || t >= c.passAt(n - 1) + 1.6)) {
    const ranks = run.trades.map((p) => p.rank).filter((r): r is number => r != null);
    const lo = Math.min(...ranks),
      hi = Math.max(...ranks);
    const where = hi <= run.depth ? `of the ${run.depth} it read` : "on the board";
    const fact = ranks.length ? (ranks.length === 1 ? `${n === 1 ? "The pick" : "One pick"} ranked #${lo} ${where}. ` : `Picks ranked #${lo} to #${hi} ${where}. `) : "";
    return plainCaption(`${fact}Hover any name to read it.`, n > 0);
  }
  if (stage === "review") return plainCaption(n === 1 ? "The result is in." : "The results are in, read here from the top of the book.");
  if (stage === "validation") return plainCaption("The results arrive together when the check finishes.");
  if (stage === "pm") return plainCaption(t < c.callEnd ? `${run.model} is reading a ${run.promptChars.toLocaleString("en-US")}-character brief.` : "Saving its answer.");
  if (stage === "discovery") {
    if (!run.candidates) return plainCaption("The PM reviews only what this desk already holds.");
    const who = run.depth >= run.candidates ? `All ${run.candidates}` : `The ${run.depth} highest scores`;
    return plainCaption(`${who} go to the PM, with the market backdrop and what this desk already holds.`);
  }
  if (t < c.scanScored && c.scanScored !== Infinity) return plainCaption("Narrowing the market down to this desk’s watchlist.");
  if (t < c.books) return plainCaption("Reading cash and holdings.");
  return plainCaption("Six factors for every stock. The scores arrive together when scoring finishes.");
}

function pipelineAt(run: LensRun, t: number, c: LensClock, q: LensMoment, cash: number): { cells: PipelineCell[]; at: number } {
  const stage = stageAt(c, t);
  const at0 = { book: 1, discovery: 2, pm: 3, validation: 4, review: 5 }[stage];
  const rt = Math.min(t, c.done === Infinity ? t : c.done);
  const span = (a: number, b: number) => (rt < a || a === Infinity ? "" : clock(Math.max(0, Math.min(rt, b) - a)));
  const uv = run.universe ?? run.candidates;
  const lg = (n: number) => (n > 0 ? Math.max(3, (Math.log10(n + 1) / Math.log10(uv + 1)) * 100) : 0);
  const scoredN = t >= c.scored ? Math.round(run.candidates * clamp01((t - c.scored) / 2.5)) : null;
  const lit = t < c.scored ? null : Math.round(c.litFrac(t) * run.depth);
  const named = c.thoughts.filter((x) => t >= x[1]).length;
  const proposed = run.trades.filter((_, i) => t >= c.planAt(i)).length;
  const pmN = t < c.t0 ? 0 : q.thinking ? named : proposed;
  const passed = t >= c.done ? run.trades.filter((tr, i) => tr.state !== "rejected" && t >= c.passAt(i) + 1).length : 0;
  const base = run.equity || run.cash0 || 1;
  const inv = 1 - cash / base;
  const moved = Math.abs(cash - run.cash0) > 1;
  const cells: PipelineCell[] = [
    { name: "Market", value: run.universe != null ? run.universe.toLocaleString("en-US") : "—", unit: "stocks", time: "", width: lg(uv) },
    { name: "Board", value: scoredN == null ? "—" : String(scoredN), unit: "scored", time: span(0, c.scored), width: scoredN ? lg(scoredN) : 0 },
    { name: "Brief", value: lit == null ? "—" : String(lit), unit: "reach the PM", time: span(c.scored, c.t0), width: lit ? lg(lit) : 0 },
    { name: "Portfolio Manager", value: t < c.t0 ? "—" : String(pmN), unit: q.thinking ? "named" : "proposed", time: span(c.t0, c.decided), width: pmN ? lg(pmN) : 0 },
    { name: "Limits", value: t >= c.done ? `${passed} of ${run.trades.length}` : "—", unit: "passed", time: span(c.decided, c.done), width: t >= c.done && passed ? lg(passed) : 0 },
    { name: "Book", value: t >= c.books ? `${Math.round(inv * 100)}%` : "—", unit: moved ? "if approved" : "invested", time: "", width: t >= c.books ? Math.max(0, inv * 100) : 0 },
  ];
  return { cells, at: at0 };
}

export function frameAt(run: LensRun, t: number, c: LensClock = replayClock(run)): LensFrame {
  const q = momentAt(run, t, c);
  const cash = cashAt(run, t, c);
  const named = c.thoughts.filter((x) => t >= x[1]).length;
  const pipeline = pipelineAt(run, t, c, q, cash);
  const base = run.equity || run.cash0 || 1;
  return {
    stage: stageAt(c, t),
    stopped: run.stopped,
    title: titleAt(run, t, c, q),
    caption: captionAt(run, t, c, q),
    litCount: Math.round(c.litFrac(t) * run.depth),
    namedCount: named,
    focusName: q.thought ?? (q.pick >= 0 ? run.trades[q.pick].ticker : null),
    pickIndex: q.pick,
    pipeline: pipeline.cells,
    pipelineAt: pipeline.at,
    cash,
    invested: 1 - cash / base,
  };
}
