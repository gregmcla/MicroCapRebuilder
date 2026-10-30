import type { PortfolioState, Position, Transaction } from "../../../lib/types";

export interface OperativeStop {
  price: number | null;
  type: string;
  distancePct: number | null;
}

export interface QuoteIntegrity {
  state: "current" | "stale" | "failed" | "missing";
  staleCount: number;
  label: string;
}

export const INSPECTOR_SECTIONS = [
  "position",
  "chart",
  "thesis",
  "risk",
  "company",
  "record",
  "actions",
] as const;

export type InspectorSection = (typeof INSPECTOR_SECTIONS)[number];

function finitePositive(value: number | null | undefined): value is number {
  return typeof value === "number" && Number.isFinite(value) && value > 0;
}

/** Milliseconds for a book date. A bare "YYYY-MM-DD" is a market date, so it
 *  is local midnight; `new Date()` would read it as UTC midnight, which is the
 *  previous evening in New York (an Oct 29 entry showed as Oct 28). */
export function bookDateMs(value: string): number {
  const day = /^(\d{4})-(\d{2})-(\d{2})$/.exec(value);
  if (day) return new Date(Number(day[1]), Number(day[2]) - 1, Number(day[3])).getTime();
  return new Date(value).getTime();
}

export function heldDays(entryDate: string, now = Date.now()): number | null {
  const entered = bookDateMs(entryDate);
  if (!Number.isFinite(entered)) return null;
  return Math.max(1, Math.floor((now - entered) / 864e5) + 1);
}

export function operativeStop(position: Position): OperativeStop {
  const effective = finitePositive(position.effective_stop) ? position.effective_stop : null;
  const fixed = finitePositive(position.stop_loss) ? position.stop_loss : null;
  const price = effective ?? fixed;
  const type = effective
    ? (position.effective_stop_type || "operative").replaceAll("_", " ")
    : fixed
      ? "fixed"
      : "not armed";
  const suppliedDistance =
    typeof position.stop_distance_pct === "number" &&
    Number.isFinite(position.stop_distance_pct)
      ? position.stop_distance_pct
      : null;
  const distancePct =
    price != null && finitePositive(position.current_price)
      ? ((position.current_price - price) / position.current_price) * 100
      : suppliedDistance;
  return { price, type, distancePct };
}

export function quoteIntegrity(
  state: Pick<PortfolioState, "stale_alerts" | "price_failures">,
  position: Position,
): QuoteIntegrity {
  const staleCount = state.stale_alerts?.[position.ticker] ?? 0;
  if (state.price_failures?.includes(position.ticker)) {
    return { state: "failed", staleCount, label: "Quote refresh failed" };
  }
  if (!finitePositive(position.current_price)) {
    return { state: "missing", staleCount, label: "Current quote unavailable" };
  }
  if (staleCount > 0) {
    return {
      state: "stale",
      staleCount,
      label: `Stale quote · ${staleCount} failed refresh${staleCount === 1 ? "" : "es"}`,
    };
  }
  return { state: "current", staleCount: 0, label: "Quote current at book timestamp" };
}

export function positionAllocation(
  position: Position,
  state: Pick<PortfolioState, "total_equity" | "positions_value">,
): { equityPct: number | null; investedPct: number | null } {
  return {
    equityPct:
      finitePositive(state.total_equity) && Number.isFinite(position.market_value)
        ? (position.market_value / state.total_equity) * 100
        : null,
    investedPct:
      finitePositive(state.positions_value) && Number.isFinite(position.market_value)
        ? (position.market_value / state.positions_value) * 100
        : null,
  };
}

export function tickerTransactions(
  transactions: readonly Transaction[],
  ticker: string,
): Transaction[] {
  const normalized = ticker.toUpperCase();
  return transactions
    .filter((transaction) => transaction.ticker.toUpperCase() === normalized)
    .sort((a, b) => new Date(b.date).getTime() - new Date(a.date).getTime());
}

export function transactionContext(
  transaction: Transaction | undefined,
  fallback: string,
): string {
  if (!transaction) return fallback;
  const raw = transaction.trade_rationale?.trim();
  if (raw) {
    try {
      const parsed = JSON.parse(raw) as { ai_reasoning?: unknown; reasoning?: unknown };
      if (typeof parsed.ai_reasoning === "string" && parsed.ai_reasoning.trim()) {
        return parsed.ai_reasoning;
      }
      if (typeof parsed.reasoning === "string" && parsed.reasoning.trim()) {
        return parsed.reasoning;
      }
    } catch {
      return raw;
    }
  }
  return transaction.reason || fallback;
}

export function marketTimeMilliseconds(value: number): number | null {
  if (!Number.isFinite(value) || value <= 0) return null;
  return value >= 1e12 ? value : value * 1000;
}

export function moveInspectorSection(
  current: InspectorSection,
  key: "ArrowLeft" | "ArrowRight" | "Home" | "End",
): InspectorSection {
  if (key === "Home") return INSPECTOR_SECTIONS[0];
  if (key === "End") return INSPECTOR_SECTIONS[INSPECTOR_SECTIONS.length - 1];
  const index = INSPECTOR_SECTIONS.indexOf(current);
  const delta = key === "ArrowRight" ? 1 : -1;
  return INSPECTOR_SECTIONS[
    (index + delta + INSPECTOR_SECTIONS.length) % INSPECTOR_SECTIONS.length
  ];
}
