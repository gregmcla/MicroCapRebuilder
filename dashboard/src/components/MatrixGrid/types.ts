import type { CrossPortfolioMover, Position, Transaction, WatchlistCandidate, ScanJobStatus, TradeRationale } from "../../lib/types";

export interface MatrixPortfolio {
  id: string;
  name: string;
  abbr: string;
  color: string;
  hex: [number, number, number];
  equityCurve?: number[];
}

export interface MatrixPosition {
  ticker: string;
  portfolioId: string;
  portfolioName: string;
  portfolioAbbr: string;
  portfolioColor: string;
  portfolioHex: [number, number, number];
  value: number;
  perf: number;
  day: number;
  sparkline: number[];
  sector: string;
  vol: number | null;
  beta: number | null;
  mktCap: string;
  // Portfolio-view extras (undefined in overview mode)
  shares?: number;
  avgCost?: number;
  currentPrice?: number;
  unrealizedPnl?: number;
  stopLoss?: number;
  takeProfit?: number;
  // Operative stop (audit 0.7 / Phase 2.3) — the stop that actually fires:
  // max(fixed, trailing, volatility, regime). `stopLoss` above stays the
  // fixed stop, unchanged. Null when RiskLayer hasn't computed it yet —
  // consumers fall back to stopLoss and label it "fixed" (see
  // `operativeStop()` in constants.ts).
  effectiveStop?: number | null;
  effectiveStopType?: string | null;
  stopDistancePct?: number | null;
  entryDate?: string;
  dayChangeDollar?: number;
  regularSessionChangeDollar?: number;
  regularSessionChangePct?: number;
  extendedHoursChangeDollar?: number;
  extendedHoursChangePct?: number;
  alpha?: number;
}

export interface MatrixGridProps {
  positions: MatrixPosition[];
  portfolios: MatrixPortfolio[];
  onPositionClick?: (pos: MatrixPosition) => void;
  onBack?: () => void;
  initialFilter?: string;
  showEKG?: boolean;
  showTickerTape?: boolean;
  transactions?: Transaction[];
  watchlistCandidates?: WatchlistCandidate[];
  scanStatus?: ScanJobStatus;
  showSecondaryTabs?: boolean;
  filterOverride?: string | null;
  positionRationales?: Record<string, TradeRationale>;
  snapshots?: import("../../lib/types").Snapshot[];
  startingCapital?: number;
}

// Re-export for convenience in mapping functions
export type { CrossPortfolioMover, Position, Transaction, WatchlistCandidate, ScanJobStatus, TradeRationale };
