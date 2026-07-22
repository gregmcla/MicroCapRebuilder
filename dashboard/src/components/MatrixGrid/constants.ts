import type { CrossPortfolioMover, Position, MatrixPosition, MatrixPortfolio } from "./types";

export const PORTFOLIO_COLORS: Array<{ color: string; hex: [number, number, number] }> = [
  { color: "#22d3ee", hex: [34, 211, 238] },
  { color: "#f59e0b", hex: [245, 158, 11] },
  { color: "#a78bfa", hex: [167, 139, 250] },
  { color: "#34d399", hex: [52, 211, 153] },
  { color: "#f87171", hex: [248, 113, 113] },
  { color: "#fb923c", hex: [251, 146, 60] },
  { color: "#f472b6", hex: [244, 114, 182] },
  { color: "#bef264", hex: [190, 242, 100] },
];

export const BG_COLOR = "#040608";
export const ACCENT_GREEN = "#4ade80";
export const DANGER_RED = "#f87171";
export const MATRIX_FONT = "'Azeret Mono','JetBrains Mono','Fira Code',monospace";

export const HEAT_COLOR: Record<string, string> = {
  SPIKING: "#f87171",
  HOT: "#fb923c",
  WARM: "#facc15",
  COLD: "#555",
};

export function portfolioAbbr(id: string): string {
  const map: Record<string, string> = {
    microcap: "MC", ai: "AI", sph: "SP", new: "NW",
    largeboi: "LB", "10k": "TK", klop: "KL",
  };
  return map[id] ?? id.slice(0, 2).toUpperCase();
}

export function genSparkline(perf: number): number[] {
  const pts: number[] = [];
  let v = 50;
  const seed = Math.abs(perf * 13.7);
  for (let i = 0; i < 28; i++) {
    const r = ((seed + i * 7.3) % 100) / 100;
    v += (r - 0.47 + perf * 0.008) * 5;
    v = Math.max(5, Math.min(95, v));
    pts.push(v);
  }
  return pts;
}

export function buildPortfolioMap(
  portfolioIds: Array<{ id: string; name: string }>
): Map<string, MatrixPortfolio> {
  const sorted = [...portfolioIds].sort((a, b) => a.id.localeCompare(b.id));
  const map = new Map<string, MatrixPortfolio>();
  sorted.forEach((p, i) => {
    const palette = PORTFOLIO_COLORS[i % PORTFOLIO_COLORS.length];
    map.set(p.id, {
      id: p.id,
      name: p.name,
      abbr: portfolioAbbr(p.id),
      color: palette.color,
      hex: palette.hex,
    });
  });
  return map;
}

export function crossMoverToMatrix(
  mover: CrossPortfolioMover,
  portfolioMap: Map<string, MatrixPortfolio>
): MatrixPosition {
  const port = portfolioMap.get(mover.portfolio_id) ?? {
    id: mover.portfolio_id,
    name: mover.portfolio_name,
    abbr: portfolioAbbr(mover.portfolio_id),
    color: ACCENT_GREEN,
    hex: [74, 222, 128] as [number, number, number],
  };
  return {
    ticker: mover.ticker,
    portfolioId: port.id,
    portfolioName: port.name,
    portfolioAbbr: port.abbr,
    portfolioColor: port.color,
    portfolioHex: port.hex,
    value: mover.market_value ?? 0,
    perf: mover.pnl_pct,
    day: mover.day_change_pct ?? 0,
    sparkline: genSparkline(mover.pnl_pct),
    sector: "N/A",
    vol: null,
    beta: null,
    mktCap: "N/A",
  };
}

export function positionToMatrix(pos: Position, port: MatrixPortfolio): MatrixPosition {
  return {
    ticker: pos.ticker,
    portfolioId: port.id,
    portfolioName: port.name,
    portfolioAbbr: port.abbr,
    portfolioColor: port.color,
    portfolioHex: port.hex,
    value: pos.market_value,
    perf: pos.unrealized_pnl_pct,
    day: pos.day_change_pct ?? 0,
    sparkline: genSparkline(pos.unrealized_pnl_pct),
    sector: "N/A",
    vol: null,
    beta: null,
    mktCap: "N/A",
    shares: pos.shares,
    avgCost: pos.avg_cost_basis,
    currentPrice: pos.current_price,
    unrealizedPnl: pos.unrealized_pnl,
    stopLoss: pos.stop_loss,
    takeProfit: pos.take_profit,
    effectiveStop: pos.effective_stop,
    effectiveStopType: pos.effective_stop_type,
    stopDistancePct: pos.stop_distance_pct,
    entryDate: pos.entry_date,
    dayChangeDollar: pos.day_change,
    regularSessionChangeDollar: pos.regular_session_change,
    regularSessionChangePct: pos.regular_session_change_pct,
    extendedHoursChangeDollar: pos.extended_hours_change,
    extendedHoursChangePct: pos.extended_hours_change_pct,
    alpha: pos.alpha,
  };
}

// ── Operative stop (audit 0.7 / Phase 2.3) ──────────────────────────────────
// RiskLayer fires on max(fixed, trailing, volatility, regime) — `stopLoss` is
// only the fixed leg (the loosest of the four). These helpers surface the
// stop that actually fires, falling back to the fixed stop (labeled as such)
// when `effectiveStop` hasn't been computed yet so nothing renders blank.

export interface OperativeStop {
  stop: number | null;
  type: string | null;
  /** true when there was no effectiveStop and we fell back to the fixed stop */
  isFallback: boolean;
}

export function operativeStop(pos: MatrixPosition): OperativeStop {
  if (pos.effectiveStop != null) {
    return { stop: pos.effectiveStop, type: pos.effectiveStopType ?? null, isFallback: false };
  }
  if (pos.stopLoss != null) {
    return { stop: pos.stopLoss, type: "fixed", isFallback: true };
  }
  return { stop: null, type: null, isFallback: false };
}

export function stopTypeLabel(type: string | null): string {
  if (!type) return "FIXED";
  if (type.startsWith("min_stop_pct")) return "MIN STOP";
  return type.toUpperCase();
}

/** % the current price sits above the operative stop. Negative = through the
 *  stop. Prefers the API-precomputed value (denominator = stop price); falls
 *  back to a price-denominated calc when effectiveStop isn't available. */
export function stopDistance(pos: MatrixPosition): number | null {
  if (pos.stopDistancePct != null) return pos.stopDistancePct;
  const { stop } = operativeStop(pos);
  if (stop == null || pos.currentPrice == null || pos.currentPrice <= 0) return null;
  return ((pos.currentPrice - stop) / pos.currentPrice) * 100;
}

export const pc = (p: number): string =>
  p > 5 ? "#4ade80" : p > 0 ? "#86c98e" : p > -5 ? "#c98e86" : "#f87171";

export const pbg = (p: number): string => {
  if (p > 15) return "linear-gradient(to bottom, #1d4530 0%, #122d20 100%)";
  if (p > 5)  return "linear-gradient(to bottom, #163221 0%, #0d2417 100%)";
  if (p > 0)  return "linear-gradient(to bottom, #0f2216 0%, #08180d 100%)";
  if (p > -5) return "linear-gradient(to bottom, #22100f 0%, #160909 100%)";
  if (p > -10) return "linear-gradient(to bottom, #31110f 0%, #210c0c 100%)";
  return "linear-gradient(to bottom, #3f1414 0%, #2c0f0f 100%)";
};

export const fv = (v: number): string =>
  v >= 1000 ? `${(v / 1000).toFixed(v >= 10000 ? 0 : 1)}k` : String(Math.round(v));
