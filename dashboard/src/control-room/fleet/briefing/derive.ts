import type {
  CrossPortfolioMover,
  DigestPortfolio,
  ModelCohortStats,
  OverviewData,
} from "../../../lib/types";

export type BriefingRange = "1W" | "1M" | "3M" | "YTD" | "ALL";
export type ComparisonSort = "working" | "today" | "equity" | "name";

export interface FleetBookFacts {
  equity: number;
  startingCapital: number;
  allTimePnl: number;
  returnPct: number;
  roicPct: number;
  deployed: number;
  cash: number;
  positions: number;
  activePortfolios: number;
}

export interface TickerExposure {
  ticker: string;
  marketValue: number;
  fleetPct: number | null;
  portfolios: Array<{
    id: string;
    name: string;
    marketValue: number;
  }>;
}

export function fleetBookFacts(overview: OverviewData | undefined): FleetBookFacts | null {
  if (!overview) return null;
  const active = overview.portfolios.filter(
    (portfolio) =>
      portfolio.status !== "retired" &&
      portfolio.status !== "paused" &&
      !portfolio.exclude_from_aggregates,
  );
  return {
    equity: overview.total_equity,
    startingCapital: overview.total_starting_capital,
    allTimePnl: overview.total_all_time_pnl,
    returnPct: overview.total_return_pct,
    roicPct: overview.total_roic_pct,
    deployed: Math.max(0, overview.total_equity - overview.total_cash),
    cash: overview.total_cash,
    positions: overview.total_positions,
    activePortfolios: active.length,
  };
}

export function normalizeIndexSeries(values: number[]): number[] {
  if (values.length < 2) return [];
  const base = values[0];
  if (!Number.isFinite(base) || base === 0) return [];
  const normalized = values.map((value) => ((value / base) - 1) * 100);
  return normalized.every(Number.isFinite) ? normalized : [];
}

export function sortDigestPortfolios(
  rows: DigestPortfolio[],
  sort: ComparisonSort,
): DigestPortfolio[] {
  return [...rows].sort((a, b) => {
    if (sort === "today") return b.day_pct - a.day_pct;
    if (sort === "equity") return b.equity - a.equity;
    if (sort === "name") return a.name.localeCompare(b.name);
    return b.vs_bench_pct - a.vs_bench_pct;
  });
}

export function groupTickerExposure(
  positions: CrossPortfolioMover[],
  totalEquity: number,
): TickerExposure[] {
  const byTicker = new Map<string, TickerExposure>();
  for (const position of positions) {
    const marketValue = Number(position.market_value);
    if (!Number.isFinite(marketValue) || marketValue <= 0) continue;
    const ticker = position.ticker.trim().toUpperCase();
    if (!ticker) continue;
    const current = byTicker.get(ticker) ?? {
      ticker,
      marketValue: 0,
      fleetPct: null,
      portfolios: [],
    };
    current.marketValue += marketValue;
    current.portfolios.push({
      id: position.portfolio_id,
      name: position.portfolio_name,
      marketValue,
    });
    byTicker.set(ticker, current);
  }
  return [...byTicker.values()]
    .map((row) => ({
      ...row,
      fleetPct: totalEquity > 0 ? (row.marketValue / totalEquity) * 100 : null,
      portfolios: row.portfolios.sort((a, b) => b.marketValue - a.marketValue),
    }))
    .sort((a, b) => b.marketValue - a.marketValue);
}

export function modelSampleLabel(stats: ModelCohortStats): string {
  const sample = stats.closed;
  if (sample === 0) return "NO CLOSED SAMPLE";
  if (sample < 30) return `LOW SAMPLE · ${sample} CLOSED`;
  return `${sample} CLOSED TRADES`;
}
