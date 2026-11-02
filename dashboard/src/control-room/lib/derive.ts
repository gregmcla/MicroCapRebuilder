/** Desk derivations — port of the prototype's deskCalc/posLabel/stopDistance
 *  (b-common.js:32-56, shared/proto.js stopDistance), fed by production
 *  PortfolioState instead of the demo snapshot. */

import type { Position, Snapshot } from "./types";
import type { PortfolioState } from "../../lib/types";

/** Percent above the effective stop; null when no stop is armed. */
export function stopDistance(pos: Position): number | null {
  const stop = pos.effective_stop || pos.stop_loss;
  if (!stop || !pos.current_price) return null;
  return ((pos.current_price - stop) / pos.current_price) * 100;
}

/** A position is "hot" when within 3% of its stop AND losing (the prototype's
 * ⚠ rule). It was 6.5% until 2026-10-27: with 12% stops that lit half the
 * book, and a warning on half the book warns of nothing. */
export const HOT_STOP_PCT = 3;
export function isHot(pos: Position): boolean {
  const sd = stopDistance(pos);
  return sd != null && sd < HOT_STOP_PCT && pos.unrealized_pnl < 0;
}

export interface DeskCalc {
  equity: number;
  cash: number;
  dayPnl: number;
  dayPct: number;
  invested: number;
  deployPct: number;
  nearStop: number;
  openPnl: number;
  allTime: number;
  /** Full equity series (session closes) for the focus chart. */
  eqs: number[];
  /** Benchmark series aligned to eqs (last-known-carried-forward, prototype rule). */
  bench: number[];
  /** ~30 calendar days ≈ last 22 sessions, for the tile spark. */
  s30: number[];
  trend30: number;
  sessions: number;
}

/** Return over a sparse equity window. Placeholder zero/NaN snapshots are
 * ignored; the UI must never surface Infinity as portfolio performance. */
export function seriesReturn(values: number[]): number {
  const valid = values.filter((value) => Number.isFinite(value) && value > 0);
  if (valid.length < 2) return 0;
  return (valid[valid.length - 1] / valid[0] - 1) * 100;
}

export function deskCalc(state: PortfolioState): DeskCalc {
  const snaps: Snapshot[] = state.snapshots ?? [];
  const eqs = snaps.map((s) => s.total_equity);
  const s30 = eqs.slice(-22);
  const trend30 = s30.length > 2 ? seriesReturn(s30) : 0;
  const positions = state.positions ?? [];
  const invested = positions.reduce((sum, p) => sum + p.market_value, 0);
  const nearStop = positions.filter(isHot).length;
  const openPnl = positions.reduce((sum, p) => sum + p.unrealized_pnl, 0);
  const equity = state.total_equity;
  const dayPnl = state.day_pnl;
  const dayPct = equity - dayPnl !== 0 ? (dayPnl / (equity - dayPnl)) * 100 : 0;
  // benchmark: carry the last known value forward across gaps (prototype rule)
  let lastBench = 0;
  for (const s of snaps) {
    if (s.benchmark_value) { lastBench = s.benchmark_value; break; }
  }
  const bench = snaps.map((s) => {
    if (s.benchmark_value) lastBench = s.benchmark_value;
    return lastBench;
  });
  return {
    equity,
    cash: state.cash,
    dayPnl,
    dayPct,
    invested,
    deployPct: equity ? (invested / equity) * 100 : 0,
    nearStop,
    openPnl,
    allTime: state.total_return_pct,
    eqs,
    bench: lastBench ? bench : [],
    s30,
    trend30,
    sessions: eqs.length,
  };
}

/** Position-count label — the prototype's ambiguity-purged forms (spec §6). */
export function posLabel(
  count: number,
  maxPositions: number | null | undefined,
  long = false,
): string {
  if (!maxPositions) return `${count}${long ? " held · no cap" : ""}`;
  if (count > maxPositions) return long ? `${count} held · cap ${maxPositions} ⚠ over` : `${count} held ⚠`;
  return long ? `${count} held · cap ${maxPositions}` : `${count} of ${maxPositions}`;
}

/** Short PM model label for either supported provider. */
export function prettyModel(m: string | null | undefined): string {
  const model = m || "no PM model";
  if (model === "gpt-5.6-sol") return "GPT-5.6 Sol";
  if (model === "gpt-5.6-terra") return "GPT-5.6 Terra";
  if (model === "gpt-5.6-luna") return "GPT-5.6 Luna";
  // claude-sonnet-5-5 → Sonnet 5.5, claude-opus-4-8 → Opus 4.8
  const claude = /^claude-(opus|sonnet|haiku|fable)-(\d+)(?:-(\d+))?$/.exec(model);
  if (claude) {
    const family = claude[1][0].toUpperCase() + claude[1].slice(1);
    return `${family} ${claude[2]}${claude[3] ? "." + claude[3] : ""}`;
  }
  return model.replace(/^claude-/, "");
}

/** Mandate hint: config display hint when present, else the dna's first clause. */
export function mandateHint(config: Record<string, unknown> | undefined): string {
  const display = config?.display_hint;
  if (typeof display === "string" && display.trim()) return display.trim();
  const dna = config?.strategy_dna ?? config?.dna;
  if (typeof dna === "string" && dna.trim()) {
    const first = dna.trim().split(/[.;\n]/)[0] ?? "";
    return first.length > 44 ? first.slice(0, 44).trimEnd() + "…" : first;
  }
  return "";
}

/** Standing rule: curated lines for the four desks named in the approved design
 *  (b-common.js:14-19); every other desk uses the dna-excerpt fallback branch. */
const STANDING_RULE: Record<string, string> = {
  max: "“Factor bar is absolute — calm first, value second, pmom >85 disqualifies. Size is the only dial that moves with regime.”",
  max2: "“The issue was never participation — it was which factor I participated in. Volume and calmness lead; momentum is a disqualifier.”",
  "quiet-strength": "“The valuation floor is the only entry filter with a winning record. A high quant score is not a floor.”",
  "consensus-lag": "“A name is not investable until the stale assumption, the measurable line, and a dated falsifier are written down.”",
};

export function standingRule(portfolioId: string, config: Record<string, unknown> | undefined): string {
  if (STANDING_RULE[portfolioId]) return STANDING_RULE[portfolioId];
  const dna = config?.strategy_dna ?? config?.dna;
  const text = typeof dna === "string" ? dna : "";
  return "“" + text.slice(0, 130).trim() + "…”";
}

/** Desk codes D-01… assigned by registry order (stable spatial identity). */
export function deskCodes(ids: string[]): Record<string, string> {
  const codes: Record<string, string> = {};
  ids.forEach((id, i) => {
    codes[id] = "D-" + String(i + 1).padStart(2, "0");
  });
  return codes;
}
