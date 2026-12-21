/** Control Room contract types.
 *  New Phase 2 §8 contracts (fleet, events, preview, decisions) mirror the
 *  Stage 1 backend exactly; existing contracts are re-used from lib/types.ts. */

import type { Position, Snapshot, SessionStatus } from "../../lib/types";

export type { Position, Snapshot, SessionStatus };

/* ---------- GET /api/fleet/status-vector ---------- */
export type Led = "ok" | "warn" | "fault" | "info" | "off";

export interface DeskException {
  code: "SCAN_DEGRADED" | "OVER_CAP" | "FROZEN_QUOTES" | "INCUBATING" | "FALLBACK" | string;
  text: string;
  info: boolean;
}

export interface DeskStatus {
  portfolio_id: string;
  name: string;
  status: "active" | "incubating" | "paused" | "retired";
  led: Led;
  pending: number;
  pending_age_s: number | null;
  analyzing: boolean;
  exceptions: DeskException[];
  /** Exactly one desk fleet-wide pulses: the oldest batch awaiting decisions. */
  pulse: boolean;
}

export interface StatusVector {
  generated_at: string;
  desks: DeskStatus[];
}

/* ---------- GET /api/fleet/obligations ---------- */
export interface ObligationBatch {
  mode: string;
  trace_id: string | null;
  buys: number;
  sells: number;
  validator_rejected: number;
  total: number;
}

export interface Obligation {
  kind:
    | "pending_batch"
    | "analysis_running"
    | "degraded_scan"
    | "frozen_quotes"
    | "over_cap"
    | "ai_bypassed"
    | "ledger_divergence"
    | "blocked_sell"
    | "preservation_unreadable";
  portfolio_id: string;
  name: string;
  age_s: number | null;
  headline: string;
  detail: string;
  batch?: ObligationBatch;
}

export interface ObligationsDoc {
  generated_at: string;
  items: Obligation[];
}

/* ---------- GET /api/system/events ---------- */
export interface SystemEvent {
  ts: string;
  kind: "ANALYZE" | "EXECUTE" | "SCAN" | "BOOKS" | "MAINT" | string;
  level: "ok" | "warn" | "fault";
  portfolio_id: string | null;
  text: string;
  meta?: Record<string, unknown>;
}

export interface FleetHealthDesk {
  portfolio_id: string;
  status: string;
  degraded: boolean;
  coverage_pct: number | null;
  bars_covered: number | null;
  universe: number | null;
  board: number | null;
  reasons: string[];
  warnings?: string[];
  started_at: string | null;
  finished_at: string | null;
}

/* ---------- GET /api/system/market-view ---------- */
// Trend and Risk weather per benchmark, with the classifier's input health.
export interface MarketViewRow {
  symbol: string;
  status: "OK" | "UNKNOWN" | string;
  reason: string | null;
  trend?: "UP" | "DOWN" | null;
  weather?: "CALM" | "NORMAL" | "STORMY" | null;
  weather_reason?: string | null;
  bars_used?: number;
  last_bar_date?: string | null;
  desks: string[];
  pm_desks: string[];
}

export interface MarketViewDoc {
  views: MarketViewRow[];
  unknown_count: number;
}

export interface FleetHealthDoc {
  desks: FleetHealthDesk[];
  degraded_count: number;
  all_healthy: boolean;
}

/* ---------- POST /api/{pid}/execute/preview ---------- */
export interface PreviewDecision {
  proposal_id: string;
  ticker: string;
  action_type: "BUY" | "SELL" | string;
  requested_shares: number;
  authorized_shares: number;
  outcome: "ACCEPT" | "RESIZE" | "REJECT";
  reason_codes: string[];
}

export interface PreviewResult {
  feasible: boolean;
  cash_now: number;
  proceeds: number;
  cost: number;
  cash_after: number;
  shortfall: number;
  decisions: PreviewDecision[];
  /** Buys restricted by cash/exposure limits; does not imply a rejected sell. */
  dependent_buys: string[];
  constraint_source: string;
  prices: "decision_time";
  book_prices?: "analysis_snapshot" | "persisted";
  trace_id: string | null;
  mode: string;
}

/* ---------- POST/GET /api/{pid}/analyze/decisions ---------- */
export type ReasonCode = "THESIS_WEAK" | "SIZE" | "DATA_DOUBT" | "TIMING" | "OTHER";

export interface OperatorDecision {
  /** "pass" = turned down privately; the PM is never told. */
  decision: "accept" | "reject" | "pass";
  reason_code?: ReasonCode;
  note?: string;
}

export interface DecisionsDoc {
  trace_id: string | null;
  updated_at?: string;
  decisions: Record<string, OperatorDecision>;
}

/* ---------- pending slot (GET /api/{pid}/analyze/pending) ---------- */
export interface ProposedAction {
  action_type: "BUY" | "SELL" | string;
  ticker: string;
  shares: number;
  price: number;
  stop_loss: number | null;
  take_profit: number | null;
  quant_score?: number | null;
  factor_scores?: Record<string, number> | null;
  regime?: string;
  reason?: string;
  proposal_id: string;
}

export interface ReviewedAction {
  original: ProposedAction;
  decision: "APPROVE" | "MODIFY" | "VETO" | string;
  ai_reasoning: string;
  confidence: number;
  modified_shares?: number | null;
  modified_stop?: number | null;
  modified_target?: number | null;
  ai_model?: string | null;
  /** Plain lines the operator reads before deciding (e.g. a sell reason that
   *  claims a stop breach the risk layer did not flag). Absent on older slots. */
  warnings?: string[];
  /** Why a SELL was proposed: an id from review/exitReasons.ts. Null or absent
   *  (older slots, a model that gave none) reads "Reason not given". Buys have none. */
  exit_reason?: string | null;
}

/* ---------- Talk First: the operator's run plan ---------- */
export interface PlanItem {
  text: string;
  tickers: string[];
}

export interface PlanBaseline {
  held_shares: number;
  price: number | null;
  stop: number | null;
  source: "books" | "chat" | "unknown" | string;
}

export interface OperatorPlan {
  plan_id: string;
  desk: string;
  chat_id: string | null;
  /** The model that drafted it, or "operator" for a plan written by hand. */
  model: string;
  created_at: string;
  approved_at: string;
  as_of: string;
  limits: PlanItem[];
  goals: PlanItem[];
  notes: string;
  baseline: Record<string, PlanBaseline>;
  edited_from_draft: boolean;
  reactivated_from: string | null;
  /** Only on a reusable plan: how it left the active slot. */
  retired?: { event: "consumed" | "withdrawn" | string; at: string | null; trace_id: string | null };
}

export interface PlanResponse {
  limits: { item: number; status: "followed" | "not_followed"; why: string }[];
  goals: { item: number; status: "done" | "partly_done" | "not_done" | "not_done_mode"; why: string }[];
  departures: { plan_said: string; proposed: string; because: string }[];
}

export type PlanDeparture =
  | { source: "pm"; plan_said: string; proposed: string; because: string }
  | { source: "system"; ticker: string; action_type: string; proposal_id: string | null; because: string | null };

export type PlanLimitFlag =
  | { kind: "names_limited_ticker"; limit: number; limit_text: string; proposal_id: string | null; ticker: string; action_type: string }
  | { kind: "pm_reported_not_followed"; limit: number; limit_text: string; why: string };

export interface OperatorPlanReview {
  state: "steered" | "not_used" | "unreadable";
  plan: OperatorPlan | null;
  notice?: string;
  error?: string;
  response: PlanResponse | null;
  response_missing: boolean;
  problem: string | null;
  departures: PlanDeparture[];
  limit_flags: PlanLimitFlag[];
  unanswered: { limits: number[]; goals: number[] };
}

/** GET /api/{pid}/talk/plan */
export interface OperatorPlanDoc {
  active: OperatorPlan | null;
  reusable: OperatorPlan | null;
  error: string | null;
}

/** The items of a plan: what a draft holds and what approval sends. */
export interface PlanItems {
  limits: PlanItem[];
  goals: PlanItem[];
  notes: string;
}

/** One line of a Talk First chat (GET /api/{pid}/talk/{chat_id}). */
export interface TalkRecord {
  type: "context" | "user" | "assistant" | "plan_draft" | "error";
  kind?: "message" | "make_plan" | "draft_dna";
  at?: string;
  text?: string;
  as_of?: string;
  sections?: string[];
  thinking_summary?: string;
  stop_reason?: string | null;
  stop_details?: { type?: string; category?: string | null; explanation?: string | null } | null;
  model?: string;
  fell_back?: boolean;
  cost_usd?: number;
  draft_id?: string;
  draft?: PlanItems;
}

export interface TalkChat {
  chat_id: string;
  as_of: string;
  sections: string[];
  records: TalkRecord[];
  spent_usd: number;
  ceiling_usd: number;
  busy: boolean;
}

export interface TalkStart {
  chat_id: string;
  as_of: string;
  ceiling_usd: number;
  spent_usd: number;
}

export interface TalkProgress {
  status: "running" | "idle";
  thinking?: string;
  started_at?: string;
}

/** POST /api/{pid}/talk/{chat_id}/plan-draft */
export interface PlanDraft {
  type: "plan_draft";
  draft_id: string;
  draft: PlanItems;
  model: string;
  at: string;
}

export interface PendingSlot {
  pending?: boolean;
  approved?: ReviewedAction[];
  modified?: ReviewedAction[];
  vetoed?: ReviewedAction[];
  summary?: {
    total_proposed: number;
    approved: number;
    modified: number;
    vetoed: number;
    can_execute: boolean;
    counts_recorded?: boolean;
  };
  regime?: string;
  timestamp?: string;
  ai_mode?: string;
  mode?: string;
  trace_id?: string;
  pending_journal?: {
    portfolio_id: string;
    draft: string;
    claim_set?: unknown;
    created_at?: string;
    committed?: boolean;
    /** Talk First: an operator plan steered this run. */
    steered?: boolean;
    operator_plan_id?: string;
  } | null;
  portfolio_thesis?: string | null;
  /** Talk First: set only when the desk had a plan (or an unreadable plan file). */
  steered?: boolean;
  operator_plan?: OperatorPlanReview | null;
  retry_state?: {
    status: "RETRYABLE" | string;
    attempts: number;
    completed: number;
    remaining: number;
    last_attempt_at: string;
    message?: string;
  };
}

/* ---------- POST /api/{pid}/execute ---------- */
export interface RejectedItem {
  proposal_id: string;
  reason_code: ReasonCode;
  note?: string;
}

export interface ExecuteResult {
  executed: number;
  completed?: number;
  blocked?: boolean;
  /** Why execution was refused when it was not the market gate. */
  blocked_reason?: string;
  retryable?: boolean;
  terminal?: boolean;
  retryable_proposal_ids?: string[];
  market_status?: string;
  message?: string;
  trace_id?: string | null;
  transactions?: Array<{
    transaction_id: string;
    ticker: string;
    action: string;
    shares: number;
    price: number;
    total_value: number;
    trade_rationale?: string;
    quote_provenance?: QuoteProvenance | null;
  }>;
  execution_summary?: {
    proposed: { buys: number; sells: number };
    executed: { buys: number; sells: number };
    dropped: Array<{
      ticker: string;
      reason: string;
      proposal_id?: string;
      dropped_at?: string;
      action_type?: string;
      shares?: number;
      price?: number;
      reason_codes?: string[];
      retryable?: boolean;
      retry_reason?: string | null;
    }>;
    ai_mode?: string;
  };
}

export interface QuoteProvenance {
  source: string;
  quote_at: string;
  age_seconds: number | null;
  quote_session: string;
  execution_session: string;
  is_live: boolean;
  policy: "fresh_extended_1m" | "bounded_last_observed_1m" | string;
}

/* ---------- decision traces (existing /api/{pid}/decisions/*) ---------- */
export interface DecisionTraceSummaryLite {
  trace_id: string;
  started_at?: string;
  timestamp?: string;
  completed_at?: string;
  duration_ms?: number;
  mode?: string;
  branch?: string;
  approved?: number;
  modified?: number;
  vetoed?: number;
  /** False for cycles recorded before modified and vetoed were counted for real (they always read 0). */
  counts_recorded?: boolean;
  tickers?: string[];
  proposal_ids?: string[];
  final_summary?: {
    total_proposed: number;
    approved: number;
    modified: number;
    vetoed: number;
    can_execute: boolean;
  };
}

export interface DecisionTraceDoc {
  trace_id: string;
  portfolio_id: string;
  portfolio_name?: string;
  analyze_mode?: string;
  branch?: string;
  started_at?: string;
  completed_at?: string;
  duration_ms?: number;
  final_summary?: Record<string, unknown>;
  config_snapshot?: Record<string, unknown>;
  steps?: Array<{
    step_name?: string;
    name?: string;
    started_at?: string;
    duration_ms?: number;
    [key: string]: unknown;
  }>;
  execute_step?: {
    transactions_written?: Array<{
      proposal_id?: string;
      transaction_id?: string;
      ticker: string;
      action: "BUY" | "SELL" | string;
      shares: number;
      price: number;
    }>;
    drops?: unknown[];
    [key: string]: unknown;
  };
}

/* ---------- factor efficacy (existing /api/{pid}/factor-efficacy) ---------- */
export interface FactorEfficacyEntry {
  ic?: Record<string, number>;
  ic_mean: number | null;
  n: number;
  top_decile_alpha?: number | null;
  bottom_decile_alpha?: number | null;
  verdict: "PREDICTIVE" | "NEUTRAL" | "INVERTED" | "UNKNOWN" | string;
}

export interface FactorEfficacyDoc {
  portfolio_id: string;
  generated_at: string;
  lookback_days?: number;
  benchmark?: string;
  factors: Record<string, FactorEfficacyEntry>;
  degraded?: boolean;
}

/* ---------- journal (existing /api/portfolios/{id}/journal) ---------- */
export interface JournalDoc {
  content: string;
  versions: Array<{ ts?: string; timestamp?: string; content?: string; [k: string]: unknown }>;
  total_versions: number;
}

/* ---------- GET /api/{id}/equity-curve: every recorded session ---------- */
export interface EquityCurveDoc {
  points: Array<{ date: string; total_equity: number; day_pnl: number | null }>;
}

/** GET /api/{id}/equity-curve?full=true: whole snapshot rows for every recorded session. */
export interface SnapshotHistoryDoc {
  points: Array<{
    date: string;
    total_equity: number;
    day_pnl: number | null;
    cash: number | null;
    positions_value: number | null;
    day_pnl_pct: number | null;
    benchmark_value: number | null;
    regular_session_pnl: number | null;
  }>;
}

/** GET /api/{pid}/equity-intraday: the latest session in 5-minute steps,
 *  current holdings priced through the day plus cash (an approximation). */
export interface EquityIntradayDoc {
  points: Array<{ t: string; equity: number }>;
  session: string | null;
  missing: string[];
}

/** One version of a desk's Strategy DNA and the settings derived from it
 *  (GET /api/portfolios/{pid}/dna/history, newest first). */
export type DnaHistorySource = "baseline" | "settings" | "chat" | "rollback" | "created" | "forked";

export interface DnaHistoryEntry {
  version: number;
  dna: string;
  dna_sha256: string;
  settings: Record<string, unknown>;
  derivation: unknown;
  changed_at: string | null;
  source: DnaHistorySource;
  chat_id: string | null;
  parent_id: string | null;
  /** The PUT /config changes that restore this version (source "rollback"). */
  rollback_changes: Record<string, unknown>;
}

export interface DnaHistoryDoc {
  entries: DnaHistoryEntry[];
}

/** The Mandate gate (GET /api/{pid}/mandate and its siblings). Mirrors
 *  scripts/mandate_gate.py `summary`, `pass_status` and the scan-health block. */
export type MandateVerdict = "in" | "borderline" | "out";
export type MandateRowStatus = "waiting" | "out" | "on_board" | "eligible_below_cutoff";

export interface MandateRow {
  ticker: string;
  name: string;
  verdict: MandateVerdict | null;
  reason: string;
  basis: string | null;
  judged_at: string | null;
  score: number | null;
  rank: number | null;
  on_board: boolean;
  pinned: boolean;
  held: boolean;
  override: { action: "in" | "out"; note: string; at: string | null } | null;
  override_predates_dna: boolean;
  named_at_creation: boolean;
  status: MandateRowStatus;
}

export interface MandatePassStatus {
  status: "none" | "running" | "interrupted" | "complete" | "error";
  started_at?: string;
  finished_at?: string;
  done?: number;
  total?: number;
  error?: string | null;
  cost_usd?: number;
  judged?: number;
  failed?: number;
  skipped?: number;
  waiting?: number;
  stop_reason?: string | null;
  dna_hash?: string;
}

/** The `mandate` block the scan writes into scan health. */
export interface MandateBlock {
  mode: "off" | "shadow" | "enforce";
  dna_hash: string | null;
  pool: number;
  in: number;
  out: number;
  borderline: number;
  waiting: number;
  failed: number;
  overrides_applied: number;
  eligible: number;
  core: number;
  coverage: number;
  requests: number;
  cost_usd: number;
  model: string | null;
  status: "pass" | "blocked" | "shadow";
  reason: string | null;
  first_enforced: boolean;
}

export interface MandateEstimate {
  names: number;
  waiting_for_facts: number;
  requests: number;
  est_usd: number;
  max_names: number;
  usd_left_today: number;
}

export interface MandateDoc {
  mode: "off" | "shadow" | "enforce";
  dna_hash: string;
  dna_saved_at: string | null;
  counts: { in: number; borderline: number; out: number; waiting: number };
  last_scan: MandateBlock | null;
  pass: MandatePassStatus;
  estimate: MandateEstimate | null;
  rows: MandateRow[];
  verdict_error?: string;
  rows_error?: string;
  estimate_error?: string;
  last_scan_error?: string;
}

export interface CorePinResult {
  ticker: string;
  pinned: boolean;
  still_core_via_watchlist?: boolean;
}
