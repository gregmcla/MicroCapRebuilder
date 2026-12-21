/** TypeScript interfaces for API responses. */

export interface TickerInfo {
  ticker: string;
  name: string;
  description: string | null;
  sector: string | null;
  industry: string | null;
  website: string | null;
  employees: number | null;
  market_cap: number | null;
  trailing_pe: number | null;
  forward_pe: number | null;
  week_52_high: number | null;
  week_52_low: number | null;
  analyst_target: number | null;
  analyst_rating: string | null;
  analyst_count: number | null;
  dividend_yield: number | null;
  beta: number | null;
}

// --- Portfolio types ---

export interface PortfolioMeta {
  id: string;
  name: string;
  universe: string;
  created: string;
  starting_capital: number;
  exclude_from_aggregates: boolean;
  status: "active" | "incubating" | "paused" | "retired";
  in_rotation: boolean;
  can_execute: boolean;
  counts_toward_aggregates: boolean;
}

/** The desk's reading of a mandate — every param with its reasoning. */
export interface MandateInterview {
  refined_dna: string;
  name: string;
  id_suggestion?: string;
  universe: string;
  universe_why?: string;
  params: Record<string, { value: number; why?: string }>;
  screener?: { sectors?: string[]; industries?: string[]; market_cap_min?: number; market_cap_max?: number; why?: string };
  curated_tickers?: { ticker: string; sector?: string; rationale?: string }[];
  watchlist_note?: string;
  mandate_original?: string;
  screener_names?: ScreenerNames | null;
}

export interface BirthResult {
  id: string;
  name: string;
  universe: string;
  status: string;
  lineage?: string | null;
  refined_dna: string;
  reasoning: Record<string, string>;
  screener_names?: ScreenerNames | null;
  day_zero?: unknown;
}

export interface PortfolioList {
  portfolios: PortfolioMeta[];
  default_portfolio: string;
}

export interface PortfolioSummary {
  id: string;
  name: string;
  universe: string;
  equity: number;
  cash: number;
  positions_value: number;
  num_positions: number;
  regime: string | null;
  unrealized_pnl: number;
  day_pnl: number;
  session_status?: SessionStatus;
  regular_session_pnl?: number;
  extended_hours_pnl?: number;
  all_time_pnl: number;
  total_return_pct: number;
  deployed_pct: number;
  sparkline?: number[];
  equity_curve?: number[];
  error?: string;
  exclude_from_aggregates?: boolean;
  status?: "active" | "incubating" | "paused" | "retired";
}

export interface CrossPortfolioMover {
  portfolio_id: string;
  portfolio_name: string;
  ticker: string;
  pnl: number;
  pnl_pct: number;
  market_value?: number;
  day_change_pct?: number;
}

export interface OverviewData {
  total_equity: number;
  total_cash: number;
  total_day_pnl: number;
  session_status?: SessionStatus;
  execution_window?: {
    allowed: boolean;
    market_status: "OPEN" | "PRE_MARKET" | "AFTER_HOURS" | "CLOSED" | "WEEKEND" | string;
    requires_extended_quote: boolean;
    quote_policy?: "live_cross_checked" | "fresh_extended_1m" | "last_observed_1m" | string;
    message: string;
  };
  total_regular_session_pnl?: number;
  total_extended_hours_pnl?: number;
  total_unrealized_pnl: number;
  total_all_time_pnl: number;
  total_starting_capital: number;
  total_return_pct: number;
  total_roic_pct: number;
  total_positions: number;
  top_movers: CrossPortfolioMover[];
  bottom_movers: CrossPortfolioMover[];
  all_positions: CrossPortfolioMover[];
  portfolios: PortfolioSummary[];
}

export interface CreatePortfolioRequest {
  id: string;
  name: string;
  universe: string;
  starting_capital: number;
  sectors?: string[];
  sector_weights?: Record<string, number>;
  trading_style?: string;
  ai_config?: AiConfig;
  ai_driven?: boolean;
  strategy_dna?: string;
}

// --- Existing types ---

export interface Position {
  ticker: string;
  shares: number;
  avg_cost_basis: number;
  current_price: number;
  market_value: number;
  unrealized_pnl: number;
  unrealized_pnl_pct: number;
  stop_loss: number;
  take_profit: number;
  entry_date: string;
  day_change?: number;
  day_change_pct?: number;
  regular_session_change?: number;
  regular_session_change_pct?: number;
  extended_hours_change?: number;
  extended_hours_change_pct?: number;
  alpha?: number;
  // Operative stop (audit 0.7 / Phase 2.3) — the stop that actually fires:
  // max(fixed, trailing, volatility, regime). stop_loss above remains the
  // fixed stop only. Null when RiskLayer hasn't computed it yet for this
  // position — UI falls back to stop_loss and labels it "fixed".
  effective_stop?: number | null;
  effective_stop_type?: string | null;
  stop_distance_pct?: number | null;
}

export type SessionStatus = "regular_hours" | "after_hours" | "pre_market" | "closed";

export interface TradeRationale {
  ai_decision: "APPROVE" | "MODIFY" | "VETO" | string;
  ai_confidence?: number | null;
  ai_reasoning: string;
  mandate_fit?: {
    dna_quote: string;
    evidence_fields: string[];
    reasoning: string;
  } | null;
  quant_reason: string;
  regime: string;
  top_factors: Array<{ name: string; score: number }>;
}

export interface Transaction {
  transaction_id: string;
  date: string;
  ticker: string;
  action: "BUY" | "SELL";
  shares: number;
  price: number;
  total_value: number;
  stop_loss: number | null;
  take_profit: number | null;
  reason: string;
  factor_scores?: string | null;
  composite_score?: number | null;
  regime_at_entry?: string | null;
  signal_rank?: number | null;
  realized_pnl?: number | null;
  realized_pnl_pct?: number | null;
  entry_price?: number | null;
  trade_rationale?: string | null;
  source_proposal_id?: string | null;
  source_trace_id?: string | null;
}

// ── Decision Trace (Feature #9) ──────────────────────────────────────────────

export interface DecisionTraceSummary {
  trace_id: string;
  timestamp: string;
  mode: string;
  branch: string;
  approved: number;
  modified: number;
  vetoed: number;
  tickers: string[];
  proposal_ids: string[];
}

export interface DecisionStep {
  step_name: string;
  step_type: string;
  started_at: string;
  duration_ms: number;
  error?: string | null;
  // Type-specific fields are accessed by step_type — kept as a permissive map.
  [key: string]: unknown;
}

export interface DecisionTrace {
  trace_id: string;
  portfolio_id: string;
  portfolio_name: string;
  analyze_mode: string;
  branch: string;
  started_at: string;
  completed_at: string;
  duration_ms: number;
  steps: DecisionStep[];
  final_summary: Record<string, unknown>;
  config_snapshot: Record<string, unknown>;
  execute_step?: DecisionStep | null;
}

export interface DecisionDiff {
  trace_a: { trace_id: string; timestamp: string };
  trace_b: { trace_id: string; timestamp: string };
  deltas: Array<{
    step_type: string;
    kind: string;
    [key: string]: unknown;
  }>;
}

// ── Position Lineage (Feature #17) ───────────────────────────────────────────

export type LineageEventKind =
  | "watchlist_added"
  | "watchlist_removed"
  | "scored"
  | "ai_considered"
  | "buy"
  | "sell"
  | "stop_adjusted"
  | "post_mortem";

export interface BaseLineageEvent {
  kind: LineageEventKind;
  timestamp: string;
  ticker: string;
  // Per-variant fields are accessed dynamically — kept permissive for the
  // tree renderer. Specific variant types below add the concrete fields.
  [key: string]: unknown;
}

export interface LineageResponse {
  ticker: string;
  portfolio_id: string;
  events: BaseLineageEvent[];
}

export interface LineageSummary {
  ticker: string;
  first_seen: string | null;
  first_bought: string | null;
  last_traded: string | null;
  total_trades: number;
  total_pnl: number;
  /** Shares still held after every buy and sale (absent on older servers). */
  shares_held?: number;
  /** "partly_sold" = a trim that left shares: still held, not closed. */
  current_status: "held" | "partly_sold" | "closed" | "unknown";
}

// ── DNA Genome (Feature #16) ─────────────────────────────────────────────────

export const DNA_AXES = [
  "time_horizon",
  "aggression",
  "concentration",
  "regime_sensitivity",
  "momentum_bias",
  "quality_bias",
  "catalyst_hunting",
  "drawdown_discipline",
] as const;

export type DnaAxis = typeof DNA_AXES[number];

export interface DnaGenome {
  time_horizon: number;
  aggression: number;
  concentration: number;
  regime_sensitivity: number;
  momentum_bias: number;
  quality_bias: number;
  catalyst_hunting: number;
  drawdown_discipline: number;
  confidence: number;
  window: string;
}

export interface DnaProfile {
  portfolio_id: string;
  portfolio_name: string;
  stated: DnaGenome;
  measured: DnaGenome;
  drift: Record<DnaAxis, number>;
  drift_summary: string;
  axes: readonly DnaAxis[];
}

export interface DnaClusterPoint {
  id: string;
  name: string;
  x: number;
  y: number;
  genome: DnaGenome;
}

export interface DnaCluster {
  mode: "stated" | "measured";
  window: string;
  axes: readonly DnaAxis[];
  portfolios: DnaClusterPoint[];
  variance_explained: [number, number];
  axis_loadings: Record<DnaAxis, [number, number]>;
}

export interface Snapshot {
  date: string;
  cash: number;
  positions_value: number;
  total_equity: number;
  day_pnl: number;
  day_pnl_pct: number;
  benchmark_value: number | null;
  /** Close to close. Null on older rows; day_pnl also carries after-hours prices. */
  regular_session_pnl?: number | null;
}

export interface RegimeAnalysis {
  regime: string;
  sma_50: number;
  sma_200: number;
  benchmark_price: number;
}

/** An Update's result. `kept` holdings got no new price and keep their saved mark. */
export interface PriceUpdate {
  session: string;
  /** One plain statement, e.g. "Market Closed. Prices Are Today's Close." */
  message: string;
  kept: string[];
}

export interface PortfolioState {
  cash: number;
  positions: Position[];
  transactions: Transaction[];
  snapshots: Snapshot[];
  regime: string;
  regime_analysis: RegimeAnalysis | null;
  positions_value: number;
  total_equity: number;
  num_positions: number;
  config: Record<string, unknown>;
  ai_driven?: boolean;
  /** The model Analyze uses: the desk's ai_model, else the default. */
  pm_model?: string;
  /** Current holdings only: {ticker: consecutive_failed_quote_refreshes}. */
  stale_alerts: Record<string, number>;
  price_failures: string[];
  /** Only on the Update response: what the Update did to each holding's price. */
  price_update?: PriceUpdate;
  day_pnl: number;
  day_pnl_pct: number;
  session_status?: SessionStatus;
  regular_session_pnl?: number;
  regular_session_pnl_pct?: number;
  extended_hours_pnl?: number;
  extended_hours_pnl_pct?: number;
  total_return_pct: number;
  all_time_pnl: number;
  realized_pnl: number;
  cagr_pct: number;
  spx_return_pct?: number | null;
  ndx_return_pct?: number | null;
  rut_return_pct?: number | null;
  spx_alpha?: number | null;
  ndx_alpha?: number | null;
  rut_alpha?: number | null;
  starting_capital: number;
  timestamp: string;
  position_rationales?: Record<string, TradeRationale>;
}

export interface RiskComponent {
  name: string;
  /** null when the component's input is missing: a missing input is not a grade. */
  score: number | null;
  weight: number;
  value: number;
  threshold_warning: number;
  threshold_danger: number;
  status: "OK" | "WARNING" | "DANGER" | "NO_DATA";
  narrative: string;
  available?: boolean;
  /** What is missing, when the component is not scored. */
  reason?: string | null;
  /** Positions behind a warning (Stop Proximity, Concentration). */
  tickers?: string[];
}

export interface RiskScoreboard {
  /** null (risk_level "UNKNOWN", risk_color "gray") when too few components have data. */
  overall_score: number | null;
  risk_level: string;
  risk_color: string;
  components: RiskComponent[];
  narrative: string;
  recommended_actions: string[];
  unavailable_reason?: string | null;
}

export interface Warning {
  id: string;
  severity: "info" | "medium" | "high" | "critical";
  title: string;
  description: string;
  category: string;
  metric_name: string | null;
  metric_value: number | null;
  threshold: number | null;
  action_suggestion: string;
  timestamp: string;
}

// --- Performance types ---

export interface HealthComponent {
  name: string;
  /** null (with grade null) when the component's input is missing. */
  score: number | null;
  weight: number;
  grade: string | null;
  details: Record<string, unknown>;
  issues: string[];
  strengths: string[];
  available?: boolean;
  /** What is missing, when the component is not scored. */
  reason?: string | null;
}

export interface StrategyHealth {
  /** null (with grade null, pivot_urgency "unknown") when there is too little data to grade. */
  score: number | null;
  grade: string | null;
  grade_description: string;
  components: HealthComponent[];
  diagnosis: string;
  what_working: string[];
  what_struggling: string[];
  recommendations: string[];
  pivot_recommended: boolean;
  /** none, low, medium, high, critical, or "unknown" when the strategy is not graded. */
  pivot_urgency: string;
  unavailable_reason?: string | null;
}

export interface FactorAttribution {
  factor: string;
  contribution: number;
  contribution_pct: number;
  narrative: string;
}

export interface TradeContribution {
  ticker: string;
  pnl: number;
  pnl_pct: number;
  entry_date: string;
  factor_scores: Record<string, number>;
  regime_at_entry: string;
  is_realized: boolean;
}

export interface PerformanceAttribution {
  period: string;
  start_date: string;
  end_date: string;
  total_return: number;
  total_return_pct: number;
  attribution_by_factor: Record<string, number>;
  factor_details: FactorAttribution[];
  attribution_by_regime: Record<string, number>;
  top_contributors: TradeContribution[];
  bottom_contributors: TradeContribution[];
  narrative: string;
}

export interface RiskMetrics {
  sharpe_ratio: number;
  sortino_ratio: number;
  max_drawdown_pct: number;
  calmar_ratio: number;
  volatility_annual: number;
  total_return_pct: number;
  cagr_pct: number;
  current_drawdown_pct: number;
  exposure_pct: number;
  days_tracked: number;
  benchmark_return_pct: number;
  alpha_pct: number;
  beta?: number;
}

export interface PerformanceData {
  health: StrategyHealth;
  attribution: PerformanceAttribution | null;
  metrics: RiskMetrics | null;
}

export interface FactorSummaryEntry {
  factor: string;
  win_rate: number;
  total_trades: number;
  total_contribution: number;
  trend: string;
  best_regime: string;
}

export interface WeightSuggestion {
  factor: string;
  current_weight: number;
  suggested_weight: number;
  change_pct: number;
  reason: string;
  confidence: string;
}

export interface LearningData {
  factor_summary: {
    status: string;
    factors: FactorSummaryEntry[];
    total_analyzed_trades: number;
    last_updated: string;
  };
  weight_suggestions: WeightSuggestion[];
}

export interface MarketIndex {
  value: number;
  change_pct: number;
  sparkline: number[];
}

export interface MarketIndices {
  sp500: MarketIndex;
  russell2000: MarketIndex;
  vix: MarketIndex;
}

// --- Chart data types ---

export interface ChartDataPoint {
  time: number;
  open: number;
  high: number;
  low: number;
  close: number;
  volume: number;
}

export interface ChartIndicators {
  rsi: (number | null)[];
  sma_20: (number | null)[];
  sma_50: (number | null)[];
}

export interface ChartData {
  ticker: string;
  range: string;
  data: ChartDataPoint[];
  indicators: ChartIndicators;
}

// --- Scan/Discovery types ---

export interface ScanResult {
  discovered: number;
  evaluated?: number;
  added: number;
  marked_stale: number;
  removed: number;
  poor_performers_removed: number;
  sector_balanced: Record<string, number>;
  total_active: number;
  elapsed_seconds?: number;
}

export interface WatchlistCandidate {
  ticker: string;
  score: number;
  score_delta?: number | null;
  blended?: number | null;
  sector: string;
  source: string;
  notes: string;
  added_date: string;
  social_heat?: string        // "COLD" | "WARM" | "HOT" | "SPIKING"
  social_rank?: number | null
  social_bullish_pct?: number | null
}

export interface WatchlistData {
  candidates: WatchlistCandidate[];
  total: number;
}

/** How a desk's screener sector and industry names read on Yahoo. */
export interface ScreenerNames {
  /** `yahoo` is a list: a family name ("Software") reads as several industries. */
  translated: { kind: "sector" | "industry"; given: string; yahoo: string[] }[];
  unmatched: { kind: "sector" | "industry"; given: string }[];
  /** Industries whose sector the desk did not list; the screen searches it anyway. */
  sector_added?: { industry: string; sector: string }[];
}

export interface ScanJobStatus {
  status: "idle" | "running" | "complete" | "error";
  started_at?: string;
  finished_at?: string;
  result?: ScanResult | null;
  error?: string | null;
  message?: string;
  last_scanned?: string | null;
  /** The last screen's name translations and misses; operator information. */
  screener_names?: ScreenerNames | null;
}

// --- Analysis types ---

export interface FactorScores {
  price_momentum: number;
  earnings_growth: number;
  quality: number;
  volume: number;
  volatility: number;
  value_timing: number;
}

export interface ProposedAction {
  action_type: "BUY" | "SELL";
  ticker: string;
  shares: number;
  price: number;
  stop_loss: number;
  take_profit: number;
  quant_score: number;
  factor_scores: FactorScores;
  regime: string;
  reason: string;
  proposal_id?: string | null;
  mandate_fit?: {
    dna_quote: string;
    evidence_fields: string[];
    reasoning: string;
  } | null;
}

export interface ReviewedAction {
  original: ProposedAction;
  decision: "APPROVE" | "MODIFY" | "VETO";
  ai_reasoning: string;
  confidence: number | null;
  modified_shares: number | null;
  modified_stop: number | null;
  modified_target: number | null;
}

export interface AnalysisSummary {
  total_proposed: number;
  approved: number;
  modified: number;
  vetoed: number;
  can_execute: boolean;
}

export interface AnalysisResult {
  proposed_actions: ProposedAction[];
  reviewed_actions: ReviewedAction[];
  approved: ReviewedAction[];
  modified: ReviewedAction[];
  vetoed: ReviewedAction[];
  summary: AnalysisSummary;
  portfolio_context: Record<string, unknown>;
  regime: string;
  timestamp: string;
  ai_mode?: "claude" | "mechanical" | "mechanical_fallback";
  trace_id?: string | null;
}

export interface ExecutionSummary {
  proposed: { buys: number; sells: number };
  executed: { buys: number; sells: number };
  dropped: Array<{ ticker: string; reason: string }>;
  ai_mode: string;
}

export interface ExecuteResponse {
  executed: number;
  completed?: number;
  blocked?: boolean;
  retryable?: boolean;
  terminal?: boolean;
  retryable_proposal_ids?: string[];
  market_status?: string;
  message?: string;
  execution_summary?: ExecutionSummary & {
    dropped: Array<{
      ticker: string;
      reason: string;
      proposal_id?: string;
      dropped_at?: string;
      retryable?: boolean;
      retry_reason?: string | null;
    }>;
  };
}

// --- Strategy generation types ---

export interface AiConfig {
  sectors?: string[];
  sector_weights?: Record<string, number>;
  trading_style?: string;
  scoring_weights?: Record<string, number>;
  stop_loss_pct?: number;
  take_profit_pct?: number;
  risk_per_trade_pct?: number;
  max_position_pct?: number;
  max_positions?: number;
  scan_types?: Record<string, boolean>;
  etf_sources?: string[];
  screener?: Record<string, unknown>;
  ai_refinement?: Record<string, unknown>;
  strategy_name?: string;
  rationale?: string;
  prompt?: string;
}

export interface SuggestConfigRequest {
  strategy_dna: string;
  starting_capital: number;
}

export interface ScreenerConfig {
  enabled: boolean;
  sectors: string[];
  industries: string[];
  market_cap_min: number;
  market_cap_max: number;
  region: string;
}

export interface AiRefinementConfig {
  enabled: boolean;
  prompt: string;
}

export interface SuggestConfigResponse {
  name: string;
  universe: string;
  etfs: string[];
  stop_loss_pct: number;
  take_profit_pct: number;
  risk_per_trade_pct: number;
  max_position_pct: number;
  max_positions: number;
  screener?: ScreenerConfig;
  ai_refinement?: AiRefinementConfig;
}

// ── System Logs ──────────────────────────────────────────────────────────────

export interface PipelineJob {
  /** unknown: the log could not be read or has no completion line. not_scheduled: a weekend.
   *  pending: today's job has no log yet. by_approval: execute has no scheduled job; trades go through approval. */
  status: "ok" | "failed" | "missing" | "unknown" | "skipped" | "not_scheduled" | "pending" | "by_approval";
  /** Per-desk counts, or null when the log reports only an exit code. */
  ok: number | null;
  failed: number | null;
  ran_at: string | null;   // "HH:MM" or null if missing
  trades?: number;         // execute job only
  /** Why the job reads unknown, failed or degraded. */
  reason?: string;
}

export interface LogEvent {
  time: string;            // "HH:MM"
  type: "scan" | "execute" | "update" | "api_restart" | "failed";
  detail: string;
}

export interface DayLog {
  date: string;            // "YYYY-MM-DD"
  pipeline: {
    scan: PipelineJob;
    execute: PipelineJob;
    update_midday: PipelineJob;
    update_close: PipelineJob;
  };
  watchdog_restarts: number;
  events: LogEvent[];
}

export interface SystemLogsResponse {
  days: DayLog[];
}

export interface OperatorHealthResponse {
  maintenance: {
    status: "missing" | "running" | "healthy" | "degraded" | "unreadable" | "unknown";
    started_at: string | null;
    finished_at: string | null;
    tasks: { name: string; reason: string; command?: string[] }[];
    results: { name: string; returncode: number; detail: string }[];
    error: string | null;
  };
  market_data: {
    status: "healthy" | "running" | "degraded" | "stale" | "stalled" | "unreadable";
    reason: string;
    required_ingest_day: string | null;
    last_full_ingest_at: string | null;
    requested: number;
    covered: number;
    coverage_pct: number | null;
    quarantined: number;
    fundamentals_failed: number;
    fundamentals_remaining_stale: number | null;
    fundamentals_last_at: string | null;
    fundamentals_persisted: boolean | null;
    lock_path: string | null;
    lock_exists: boolean;
    lock_owner_pid: number | null;
    lock_owner_alive: boolean;
    lock_age_seconds: number | null;
    last_failure: string | null;
    needs_attention: boolean;
  };
  journal_finalizations: {
    pending: number;
    degraded: number;
    desks: {
      portfolio_id: string;
      pending: number;
      degraded: number;
      oldest_created_at: string | null;
    }[];
    error: string | null;
  };
  needs_attention: boolean;
}

export interface NarrativeResponse {
  date: string;
  narrative: string | null;
  generated_at: string;
  cached: boolean;
  error?: string;
}

export interface ModelCohortStats {
  model?: string;
  buys: number;
  closed: number;
  open: number;
  wins: number;
  losses: number;
  win_rate_pct: number;
  realized_pnl: number;
  unrealized_pnl: number;
  total_pnl: number;
  total_pnl_pct: number;
  avg_per_trade_return_pct: number;
  avg_holding_days: number;
}

export interface PerPortfolioModelStats {
  portfolio_id: string;
  starting_capital: number;
  baseline: ModelCohortStats;
  challenger: ModelCohortStats;
}

export interface ModelComparisonResponse {
  attribution: "sell" | "buy";
  baseline: ModelCohortStats;
  challenger: ModelCohortStats;
  switch_date: string;
  end_date: string;
  days_remaining: number;
  portfolios_included: string[];
  total_starting_capital: number;
  by_portfolio: PerPortfolioModelStats[];
}

// --- Intelligence Brief types ---

export interface SectorBreakdownEntry {
  count: number;
  value: number;
  pct: number;
}

export interface PortfolioObservation {
  id: string;
  regime: string;
  claim: string;
  sample_size: number;
  win_rate: number;
  last_updated: string;
  first_seen?: string;
  evidence_tickers?: string[];
  state?: string;
  provenance?: string;
  artifact_type?: string;
  source_portfolio_id?: string;
  source_dna_id?: string;
}

export interface IntelligenceBriefData {
  health: StrategyHealth;
  metrics: RiskMetrics | null;
  factor_summary: LearningData["factor_summary"];
  weight_suggestions: WeightSuggestion[];
  factor_deltas: Record<string, number>;
  risk: RiskScoreboard;
  warnings: Warning[];
  sector_breakdown: Record<string, SectorBreakdownEntry>;
  top3_concentration_pct: number;
  positions_near_stop: string[];
  avg_position_age_days: number;
  avg_hold_days: number;
  most_traded_tickers: Array<{ ticker: string; count: number }>;
  config: Record<string, unknown>;
  total_return_pct: number;
  regime: string | null;
  regime_analysis: RegimeAnalysis | null;
  cash_pct: number;
  deployed_pct: number;
  num_positions: number;
  snapshots: Array<{ date: string; total_equity: number; day_pnl_pct: number }>;
  observations?: PortfolioObservation[];
  error?: string;
}

export interface AuditBriefResponse {
  brief: string | null;
  generated_at: string;
  cached: boolean;
  error?: string | null;
}

export interface ChatMessage {
  role: "user" | "assistant";
  content: string;
}

export interface ChatResponse {
  reply: string;
  error?: string | null;
}

// ── Trade Reviews ─────────────────────────────────────────────────────────

export interface ClosedTradeFactorScores {
  momentum?: number;
  quality?: number;
  earnings?: number;
  volume?: number;
  volatility?: number;
  value_timing?: number;
  [key: string]: number | undefined;
}

export interface ClosedTrade {
  trade_id: string;
  ticker: string;
  entry_date: string;
  exit_date: string;
  holding_days: number;
  entry_price: number | null;
  exit_price: number | null;
  shares: number | null;
  stop_loss: number | null;
  take_profit: number | null;
  pnl: number | null;
  pnl_pct: number | null;
  exit_reason: string;
  regime_at_entry: string;
  regime_at_exit: string;
  entry_ai_reasoning: string;
  exit_ai_reasoning: string;
  factor_scores: ClosedTradeFactorScores;
  what_worked: string;
  what_failed: string;
  recommendation: string;
  summary: string;
}

export interface TradeReviewsResponse {
  trades: ClosedTrade[];
}

export interface TradeAnalyzeResponse {
  narrative: string;
}

// ── Daily Digest types ────────────────────────────────────────────────────────

export interface DigestPortfolio {
  id: string;
  name: string;
  strategy?: string;
  equity: number;
  day_pct: number;
  day_pnl: number;
  regular_session_pnl?: number;
  extended_hours_pnl?: number;
  session_status?: SessionStatus;
  total_pct: number;
  all_time_pnl: number;
  vs_bench_pct: number;
  bench_symbol: string;
  sparkline: number[];
  trend: "ahead" | "flat" | "fading";
  error?: string;
}

export interface DigestData {
  book: {
    equity: number;
    day_pnl: number;
    day_pnl_pct: number;
    regular_session_pnl?: number;
    regular_session_pnl_pct?: number;
    extended_hours_pnl?: number;
    extended_hours_pnl_pct?: number;
    session_status?: SessionStatus;
    health: { green: number; red: number };
    vs_spy_alltime_pct: number;
    vs_spy_today_pct: number;
    curve: { range: string; book: number[]; spy: number[] };
  };
  portfolios: DigestPortfolio[];
  recap: {
    buys: { count: number; deployed: number; items: unknown[] };
    exits: { count: number; items: unknown[] };
    swings: { ticker: string; pct: number }[];
    regime: { label: string; risk: number; risk_prev: number };
  };
}

/** GET /api/portfolios/pm-models: the PM models a desk can run on. */
export interface PmModel {
  id: string;
  label: string;
  provider: "anthropic" | "openai";
}
export interface PmModelsDoc {
  models: PmModel[];
  /** What a desk without ai_model runs on. */
  default: string;
}
