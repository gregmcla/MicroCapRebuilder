/** Typed fetch wrappers for the FastAPI backend. */

import type {
  PortfolioState,
  RiskScoreboard,
  Warning,
  AnalysisResult,
  PerformanceData,
  LearningData,
  MarketIndices,
  ChartData,
  ScanJobStatus,
  WatchlistData,
  PortfolioList,
  OverviewData,
  CreatePortfolioRequest,
  PortfolioMeta,
  SuggestConfigRequest,
  SuggestConfigResponse,
  TickerInfo,
  TradeRationale,
  SystemLogsResponse,
  OperatorHealthResponse,
  NarrativeResponse,
  ModelComparisonResponse,
  IntelligenceBriefData,
  AuditBriefResponse,
  ChatMessage,
  ChatResponse,
  TradeReviewsResponse,
  TradeAnalyzeResponse,
  DigestData,
  DecisionTrace,
  DecisionTraceSummary,
  DecisionDiff,
  LineageResponse,
  LineageSummary,
  DnaProfile,
  DnaCluster,
  ExecuteResponse,
} from "./types";

/** Analysis Theater progress document — mirrors scripts/analysis_progress.py.
 *  Everything in here is real pipeline state; the payloads carry the actual
 *  numbers each stage produced. */
export interface AnalyzeStage {
  name: string;
  at_ms: number;
  payload: Record<string, unknown>;
}
export interface AnalyzeProgressDoc {
  status: "idle" | "running" | "complete" | "failed";
  portfolio_id?: string;
  mode?: string;
  started_at?: string;
  elapsed_ms?: number;
  typical_call_ms?: { p25: number; p50: number; p75: number; p90: number; n: number } | null;
  stages?: AnalyzeStage[];
  thinking?: string;
  output_chars?: number;
  /** Live X-of-Y progress within a long stage (e.g. scan scoring). */
  counters?: Record<string, { current: number; total: number | null }>;
  /** The previous run's candidate cast — carried forward for ghost rings. */
  previous?: { started_at?: string; candidates?: string[] } | null;
  /** Set when the run's process died without reporting — reported as failed
   *  rather than left pinned at "running". See scripts/analysis_progress.py. */
  orphaned?: boolean;
}

const BASE = "/api";

/** Shared low-level helpers, re-exported for the Control Room app area so it
 *  reuses this exact error-handling path instead of forking it. */
export { get as apiGet, post as apiPost, put as apiPut, del as apiDel };

/** An error from the API that keeps the HTTP status, so a screen can tell
 *  "the server said no quote exists" (404) from "the server could not be reached". */
export class ApiError extends Error {
  status: number;
  constructor(message: string, status: number) {
    super(message);
    this.name = "ApiError";
    this.status = status;
  }
}

/** Resolve a response, extracting FastAPI's `{detail: ...}` on error so the
 *  message reaching the UI explains *what* failed, not just the status code. */
async function handle<T>(res: Response): Promise<T> {
  if (!res.ok) {
    let message = `${res.status} ${res.statusText}`;
    try {
      const body = await res.json();
      if (body && typeof body === "object" && "detail" in body) {
        const d = (body as { detail: unknown }).detail;
        message = typeof d === "string" ? d : JSON.stringify(d);
      }
    } catch {
      // Error body wasn't JSON — keep the status-line message.
    }
    throw new ApiError(message, res.status);
  }
  return res.json() as Promise<T>;
}

async function get<T>(path: string): Promise<T> {
  return handle<T>(await fetch(`${BASE}${path}`, { headers: { "X-MCR-Operator-Request": "1" } }));
}

async function post<T>(path: string, body?: unknown): Promise<T> {
  return handle<T>(
    await fetch(`${BASE}${path}`, {
      method: "POST",
      headers: { "Content-Type": "application/json", "X-MCR-Operator-Request": "1" },
      body: body ? JSON.stringify(body) : undefined,
    }),
  );
}

async function put<T>(path: string, body?: unknown): Promise<T> {
  return handle<T>(
    await fetch(`${BASE}${path}`, {
      method: "PUT",
      headers: { "Content-Type": "application/json", "X-MCR-Operator-Request": "1" },
      body: body ? JSON.stringify(body) : undefined,
    }),
  );
}

async function del<T>(path: string): Promise<T> {
  return handle<T>(await fetch(`${BASE}${path}`, { method: "DELETE", headers: { "X-MCR-Operator-Request": "1" } }));
}

export const api = {
  // --- Portfolio management (no portfolio_id prefix) ---
  getPortfolios: () => get<PortfolioList>("/portfolios"),
  getAllPortfolios: () => get<PortfolioList>("/portfolios?all=true"),
  getOverview: () => get<OverviewData>("/portfolios/overview"),
  getUniverses: () => get<Record<string, { label: string }>>("/portfolios/universes"),
  createPortfolio: (req: CreatePortfolioRequest) =>
    post<{ portfolio: PortfolioMeta; message: string }>("/portfolios", req),
  deletePortfolio: (id: string) =>
    del<{ id: string; name: string; previous: string; deleted: boolean }>(`/portfolios/${id}`),
  renamePortfolio: (id: string, name: string) =>
    put<{ success: boolean; name: string }>(`/portfolios/${id}/rename`, { name }),
  suggestConfig: (req: SuggestConfigRequest) =>
    post<SuggestConfigResponse>("/portfolios/suggest-config", req),
  randomDna: () =>
    post<{ dna: string }>("/portfolios/random-dna", {}),

  // --- Portfolio-scoped endpoints ---
  getState: (pid: string) => get<PortfolioState>(`/${pid}/state`),
  refreshState: (pid: string) => get<PortfolioState>(`/${pid}/state/refresh`),
  getRisk: (pid: string) => get<RiskScoreboard>(`/${pid}/risk`),
  getWarnings: (pid: string) => get<Warning[]>(`/${pid}/warnings`),
  getPerformance: (pid: string) => get<PerformanceData>(`/${pid}/performance`),
  getLearning: (pid: string) => get<LearningData>(`/${pid}/learning`),
  analyzeProgress: (pid: string, mode: "full" | "buys_only" | "sells_only" = "full") =>
    get<AnalyzeProgressDoc>(`/${pid}/analyze/progress${mode !== "full" ? `?mode=${mode}` : ""}`),
  // ── The Hiring Desk (portfolio_factory shims) ─────────────────────────────
  interviewMandate: (mandate: string, starting_capital: number) =>
    post<import("./types").MandateInterview>("/portfolios/interview", { mandate, starting_capital }),
  birthPortfolio: (body: {
    id: string; starting_capital: number; mandate?: string;
    interview?: import("./types").MandateInterview; name?: string; incubate?: boolean;
    ai_model?: string;
  }) => post<import("./types").BirthResult>("/portfolios/birth", body),
  pmModels: () => get<import("./types").PmModelsDoc>("/portfolios/pm-models"),
  forkPortfolio: (parentId: string, body: {
    new_id: string; starting_capital: number; mandate_tweak?: string; incubate?: boolean;
  }) => post<import("./types").BirthResult>(`/portfolios/${parentId}/fork`, body),
  getJournal: (pid: string) =>
    get<{
      content: string | null;
      versions: { ts: string; source: string; chars: number; content: string }[];
      total_versions: number;
    }>(`/portfolios/${pid}/journal`),
  lifecycle: (pid: string, action: "promote" | "pause" | "resume" | "retire") =>
    post<{ id: string; status: string; previous: string }>(`/portfolios/${pid}/lifecycle`, { action }),
  recapitalize: (pid: string, amount: number, note = "") =>
    post<{ id: string; action: string; amount: number; cash: number }>(
      `/portfolios/${pid}/recapitalize`, { amount, note }),

  analyzePending: (pid: string, mode: "full" | "buys_only" | "sells_only" = "full") =>
    get<AnalysisResult | { pending: false }>(
      `/${pid}/analyze/pending${mode !== "full" ? `?mode=${mode}` : ""}`,
    ),
  analyze: (
    pid: string,
    mode: "full" | "buys_only" | "sells_only" = "full",
    force = false,
  ) => {
    const query = new URLSearchParams();
    if (mode !== "full") query.set("mode", mode);
    if (force) query.set("force", "true");
    const suffix = query.size ? `?${query.toString()}` : "";
    return post<AnalysisResult>(`/${pid}/analyze${suffix}`);
  },
  execute: (pid: string, mode: "full" | "buys_only" | "sells_only" = "full", selectedProposalIds?: string[]) =>
    post<ExecuteResponse>(
      `/${pid}/execute${mode !== "full" ? `?mode=${mode}` : ""}`,
      {
        selected_proposal_ids: selectedProposalIds,
        // Clicking Execute is the operator's explicit off-session opt-in.
        // Regular-hours requests ignore this flag.
        allow_closed: true,
      },
    ),
  /** Persist a books update through the guarded pipeline (positions + daily
   *  snapshot, under the portfolio lock). The UPDATE button's real writer —
   *  GET /state/refresh is display-only by design (2026-07-05 incident). */
  updatePrices: (pid: string) => post<PortfolioState>(`/${pid}/state/fetch`),
  scan: (pid: string) => post<ScanJobStatus>(`/${pid}/scan`),
  scanStatus: (pid: string) => get<ScanJobStatus>(`/${pid}/scan/status`),
  getWatchlist: (pid: string) => get<WatchlistData>(`/${pid}/watchlist`),
  /** `price` is the owner's price per share for a held name with no live quote.
   *  The server refuses it (409) when a live quote exists. */
  sellPosition: (pid: string, ticker: string, shares?: number, price?: number) =>
    post<{
      transaction_id: string;
      ticker: string;
      shares: number;
      total_shares: number;
      remaining_shares: number;
      price: number;
      total_value: number;
      unrealized_pnl: number;
      unrealized_pnl_pct: number;
      partial: boolean;
      price_source: "market" | "operator";
      message: string;
    }>(
      `/${pid}/sell/${ticker}`,
      shares != null || price != null
        ? { ...(shares != null ? { shares } : {}), ...(price != null ? { price } : {}) }
        : undefined,
    ),

  getQuote: (pid: string, ticker: string) =>
    get<{
      ticker: string;
      price: number;
      quoted_at: string;
      name: string;
      sector: string;
      prev_close: number | null;
      available_cash: number;
      risk_per_trade_pct: number;
      default_stop_loss_pct: number;
      default_take_profit_pct: number;
      suggested_shares: number;
    }>(`/${pid}/quote/${ticker}`),

  buyPosition: (pid: string, body: {
    ticker: string;
    shares: number;
    stop_loss_pct?: number;
    take_profit_pct?: number;
  }) =>
    post<{
      transaction_id: string;
      ticker: string;
      shares: number;
      price: number;
      total_value: number;
      stop_loss: number;
      take_profit: number;
      remaining_cash: number;
      message: string;
    }>(`/${pid}/buy`, body),

  closeAll: (pid: string) =>
    post<{
      closed: number;
      positions: Array<{ transaction_id: string; ticker: string; shares: number; price: number; total_value: number; unrealized_pnl: number; unrealized_pnl_pct: number }>;
      total_value: number;
      total_pnl: number;
      message: string;
    }>(`/${pid}/close-all`),

  // --- Portfolio config ---
  getPortfolioConfig: (pid: string) => get<Record<string, unknown>>(`/portfolios/${pid}/config`),
  /** `meta.source` records where a DNA change came from in the desk's DNA
   *  history (default "settings"); `chat_id` only with source "chat". */
  updatePortfolioConfig: (
    pid: string,
    changes: Record<string, unknown>,
    meta?: { source?: "settings" | "chat" | "rollback"; chat_id?: string },
  ) =>
    put<{
      success: boolean;
      message: string;
      rescan_queued?: boolean;
      /** Whether this save started (or found running) a full mandate-gate pass. */
      mandate_pass?: "started" | "running" | null;
      screener_names?: import("./types").ScreenerNames | null;
      /** Set when the config saved but its DNA history line was not written. */
      dna_history_error?: string;
    }>(
      `/portfolios/${pid}/config`,
      { changes, ...(meta ?? {}) },
    ),

  getDailyReport: (pid: string) => get<{ text: string }>(`/${pid}/report`),

  getTickerInfo: (pid: string, ticker: string) =>
    get<TickerInfo>(`/${pid}/position/${ticker}/info`),
  getPositionRationale: (pid: string, ticker: string) =>
    get<TradeRationale | Record<string, never>>(`/${pid}/position/${ticker}/rationale`),

  // --- Market endpoints (global, not portfolio-scoped) ---
  getMarketIndices: () => get<MarketIndices>("/market/indices"),
  getChartData: (ticker: string, range: string = "1M") =>
    get<ChartData>(`/market/chart/${ticker}?range=${range}`),

  // System logs
  getSystemLogs: (): Promise<SystemLogsResponse> =>
    get<SystemLogsResponse>("/system/logs"),

  getOperatorHealth: (): Promise<OperatorHealthResponse> =>
    get<OperatorHealthResponse>("/system/operator-health"),

  generateNarrative: (logDate?: string, regenerate?: boolean): Promise<NarrativeResponse> => {
    const params = new URLSearchParams();
    if (logDate) params.set("date", logDate);
    if (regenerate) params.set("regenerate", "true");
    const qs = params.toString();
    return get<NarrativeResponse>(`/system/narrative${qs ? `?${qs}` : ""}`);
  },

  getModelComparison: (attribution: "sell" | "buy" = "sell"): Promise<ModelComparisonResponse> =>
    get<ModelComparisonResponse>(`/system/model-comparison?attribution=${attribution}`),

  // Intelligence brief
  getIntelligenceBrief: (pid: string): Promise<IntelligenceBriefData> =>
    get<IntelligenceBriefData>(`/${pid}/intelligence-brief`),

  getAuditBrief: (pid: string, regenerate = false): Promise<AuditBriefResponse> =>
    get<AuditBriefResponse>(`/${pid}/intelligence-brief/audit${regenerate ? "?regenerate=true" : ""}`),

  postIntelligenceChat: (pid: string, messages: ChatMessage[]): Promise<ChatResponse> =>
    post<ChatResponse>(`/${pid}/intelligence-chat`, { messages }),

  // Trade reviews
  getTradeReviews: (pid: string): Promise<TradeReviewsResponse> =>
    get<TradeReviewsResponse>(`/${pid}/trade-reviews`),

  analyzeTradeReview: (pid: string, tradeId: string): Promise<TradeAnalyzeResponse> =>
    post<TradeAnalyzeResponse>(`/${pid}/trade-reviews/${tradeId}/analyze`, {}),

  // Daily Digest
  getDigest: (range = "3M"): Promise<DigestData> =>
    get<DigestData>(`/digest?range=${range}`),
  // Decision Trace (Feature #9)
  getRecentDecisions: (pid: string, limit = 20): Promise<{ traces: DecisionTraceSummary[] }> =>
    get<{ traces: DecisionTraceSummary[] }>(`/${pid}/decisions/recent?limit=${limit}`),
  getDecisionTrace: (pid: string, traceId: string): Promise<DecisionTrace> =>
    get<DecisionTrace>(`/${pid}/decisions/${traceId}`),
  resolveDecisionByProposal: (pid: string, proposalId: string): Promise<{ proposal_id: string; trace_id: string }> =>
    get<{ proposal_id: string; trace_id: string }>(`/${pid}/decisions/by_proposal/${proposalId}`),
  getDecisionsByTicker: (pid: string, ticker: string, limit = 50): Promise<{ traces: DecisionTraceSummary[] }> =>
    get<{ traces: DecisionTraceSummary[] }>(`/${pid}/decisions/by_ticker/${ticker}?limit=${limit}`),
  diffDecisions: (pid: string, a: string, b: string): Promise<DecisionDiff> =>
    get<DecisionDiff>(`/${pid}/decisions/diff?a=${a}&b=${b}`),

  // Position Lineage (Feature #17)
  getLineage: (
    pid: string,
    ticker: string,
    opts: { from?: string; limit?: number } = {},
  ): Promise<LineageResponse> => {
    const params = new URLSearchParams();
    if (opts.from) params.set("from", opts.from);
    if (opts.limit) params.set("limit", String(opts.limit));
    const qs = params.toString();
    return get<LineageResponse>(`/${pid}/lineage/${ticker}${qs ? `?${qs}` : ""}`);
  },
  getLineageSummary: (pid: string, ticker: string): Promise<LineageSummary> =>
    get<LineageSummary>(`/${pid}/lineage/${ticker}/summary`),

  // DNA Genome (Feature #16)
  getDnaProfile: (pid: string, window: string = "all"): Promise<DnaProfile> =>
    get<DnaProfile>(`/${pid}/dna?window=${window}`),
  getDnaCluster: (
    mode: "stated" | "measured" = "stated",
    window: string = "all",
  ): Promise<DnaCluster> =>
    get<DnaCluster>(`/dna/cluster?mode=${mode}&window=${window}`),
};
