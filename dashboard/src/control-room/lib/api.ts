/** Control Room API surface. Reuses the app's low-level fetch helpers (same
 *  FastAPI error unwrapping); adds the Phase 2 §8 contracts. */

import { api, apiDel, apiGet, apiPost, apiPut, type AnalyzeProgressDoc } from "../../lib/api";
import type { Snapshot } from "../../lib/types";
import type {
  DecisionsDoc,
  ExecuteResult,
  FactorEfficacyDoc,
  JournalDoc,
  ObligationsDoc,
  OperatorDecision,
  PendingSlot,
  PreviewResult,
  RejectedItem,
  StatusVector,
  SystemEvent,
  FleetHealthDoc,
  MarketViewDoc,
  DecisionTraceDoc,
  DecisionTraceSummaryLite,
  EquityCurveDoc,
  EquityIntradayDoc,
  SnapshotHistoryDoc,
  CorePinResult,
  MandateDoc,
  MandatePassStatus,
  MandateRow,
} from "./types";

export type { AnalyzeProgressDoc };

export const crApi = {
  /* The Mandate gate: what the desk's DNA keeps on and off its watchlist */
  mandate: (pid: string) => apiGet<MandateDoc>(`/portfolios/${encodeURIComponent(pid)}/mandate`),
  startMandatePass: (pid: string) =>
    apiPost<{ status: string }>(`/portfolios/${encodeURIComponent(pid)}/mandate/pass`, {}),
  mandatePass: (pid: string) =>
    apiGet<MandatePassStatus>(`/portfolios/${encodeURIComponent(pid)}/mandate/pass`),
  setMandateOverride: (pid: string, ticker: string, action: "in" | "out" | "clear", note?: string) =>
    apiPut<{ ticker: string; override: MandateRow["override"] }>(
      `/portfolios/${encodeURIComponent(pid)}/mandate/overrides/${encodeURIComponent(ticker)}`,
      { action, ...(note ? { note } : {}) },
    ),
  judgeMandateName: (pid: string, ticker: string) =>
    apiPost<{ ticker: string; row: MandateRow }>(
      `/portfolios/${encodeURIComponent(pid)}/mandate/judge/${encodeURIComponent(ticker)}`, {}),
  pinCore: (pid: string, ticker: string) =>
    apiPut<CorePinResult>(`/portfolios/${encodeURIComponent(pid)}/core/${encodeURIComponent(ticker)}`, {}),
  unpinCore: (pid: string, ticker: string) =>
    apiDel<CorePinResult>(`/portfolios/${encodeURIComponent(pid)}/core/${encodeURIComponent(ticker)}`),

  /* Existing production contracts, reused as-is */
  overview: api.getOverview,
  portfolios: api.getPortfolios,
  allPortfolios: api.getAllPortfolios,
  state: api.getState,
  /** Every recorded session, oldest first (/state carries only the last 30). */
  equityCurve: (pid: string) => apiGet<EquityCurveDoc>(`/${encodeURIComponent(pid)}/equity-curve`),
  /** Every recorded session as whole snapshot rows, oldest first, for the History and Record ranges. */
  snapshotHistory: async (pid: string): Promise<Snapshot[]> => {
    const doc = await apiGet<SnapshotHistoryDoc>(`/${encodeURIComponent(pid)}/equity-curve?full=true`);
    return doc.points.map((p) => ({
      date: p.date,
      cash: p.cash ?? 0,
      positions_value: p.positions_value ?? 0,
      total_equity: p.total_equity,
      day_pnl: p.day_pnl ?? 0,
      day_pnl_pct: p.day_pnl_pct ?? 0,
      benchmark_value: p.benchmark_value,
      regular_session_pnl: p.regular_session_pnl,
    }));
  },
  equityIntraday: (pid: string) =>
    apiGet<EquityIntradayDoc>(`/${encodeURIComponent(pid)}/equity-intraday`),
  indices: () => apiGet<import("../../lib/types").MarketIndices>("/market/indices"),
  watchlist: (pid: string) => api.getWatchlist(pid),
  quote: (pid: string, ticker: string) => api.getQuote(pid, ticker),
  performance: (pid: string) => api.getPerformance(pid),
  intelligenceBrief: (pid: string) => api.getIntelligenceBrief(pid),
  tradeReviews: (pid: string) => api.getTradeReviews(pid),
  dnaProfile: (pid: string, window = "all") => api.getDnaProfile(pid, window),
  lineage: (pid: string, ticker: string, limit = 200) =>
    api.getLineage(pid, ticker, { limit }),
  factorEfficacy: (pid: string) => apiGet<FactorEfficacyDoc>(`/${pid}/factor-efficacy`),
  journal: (pid: string) => apiGet<JournalDoc>(`/portfolios/${pid}/journal`),
  decisionsRecent: async (pid: string): Promise<DecisionTraceSummaryLite[]> => {
    const doc = await apiGet<
      DecisionTraceSummaryLite[] | { traces?: DecisionTraceSummaryLite[] }
    >(`/${pid}/decisions/recent`);
    return Array.isArray(doc) ? doc : (doc.traces ?? []);
  },
  /** The latest full Analyze in brief: its trace, time and the PM's thesis. */
  latestCall: (pid: string) =>
    apiGet<{ trace_id: string | null; timestamp?: string; thesis?: string; buys?: number; sells?: number }>(
      `/${pid}/decisions/latest-call`,
    ),
  decisionTrace: (pid: string, traceId: string) =>
    apiGet<DecisionTraceDoc>(`/${pid}/decisions/${traceId}`),
  tickerInfo: (pid: string, ticker: string) => api.getTickerInfo(pid, ticker),
  positionRationale: (pid: string, ticker: string) =>
    api.getPositionRationale(pid, ticker),
  chart: (ticker: string, range = "1M") => api.getChartData(ticker, range),
  decisionsByTicker: (pid: string, ticker: string, limit = 50) =>
    api.getDecisionsByTicker(pid, ticker, limit),
  lineageSummary: (pid: string, ticker: string) =>
    api.getLineageSummary(pid, ticker),
  risk: (pid: string) => api.getRisk(pid),
  warnings: (pid: string) => api.getWarnings(pid),
  analyzeProgress: (pid: string, mode: "full" | "buys_only" | "sells_only" = "full") =>
    api.analyzeProgress(pid, mode),
  analyzePending: (pid: string, mode: "full" | "buys_only" | "sells_only" = "full") =>
    apiGet<PendingSlot>(
      `/${pid}/analyze/pending${mode !== "full" ? `?mode=${mode}` : ""}`,
    ),
  fleetHealth: () => apiGet<FleetHealthDoc>(`/system/fleet-health`),
  marketView: () => apiGet<MarketViewDoc>(`/system/market-view`),
  systemLogs: () => api.getSystemLogs(),
  operatorHealth: () => api.getOperatorHealth(),
  systemNarrative: () => api.generateNarrative(),
  digest: (range = "3M") => api.getDigest(range),
  dnaCluster: (mode: "stated" | "measured" = "stated", window = "all") =>
    api.getDnaCluster(mode, window),
  modelComparison: (attribution: "sell" | "buy" = "sell") =>
    api.getModelComparison(attribution),
  updatePrices: (pid: string) => api.updatePrices(pid),
  scan: (pid: string) => api.scan(pid),
  scanStatus: (pid: string) => api.scanStatus(pid),
  analyze: (
    pid: string,
    mode: "full" | "buys_only" | "sells_only" = "full",
    force = false,
  ) => api.analyze(pid, mode, force),
  buy: (pid: string, body: {
    ticker: string;
    shares: number;
    stop_loss_pct?: number;
    take_profit_pct?: number;
  }) => api.buyPosition(pid, body),
  sell: (pid: string, ticker: string, shares?: number, price?: number) =>
    api.sellPosition(pid, ticker, shares, price),
  closeAll: (pid: string) => api.closeAll(pid),
  config: (pid: string) => api.getPortfolioConfig(pid),
  updateConfig: (
    pid: string,
    changes: Record<string, unknown>,
    meta?: { source?: "settings" | "chat" | "rollback"; chat_id?: string },
  ) => api.updatePortfolioConfig(pid, changes, meta),
  /** Every DNA version, newest first, each with the changes that restore it. */
  dnaHistory: (pid: string) =>
    apiGet<import("./types").DnaHistoryDoc>(`/portfolios/${pid}/dna/history`),
  lessons: (pid: string) => apiGet<import("../intelligence/lessons").LessonsView>(`/portfolios/${pid}/lessons`),
  decideLesson: (pid: string, lessonId: string, decision: "approve" | "demote") =>
    apiPost<{ lesson_id: string; status: string }>(
      `/portfolios/${pid}/lessons/${encodeURIComponent(lessonId)}/decision`, { decision }),
  memory: (pid: string) =>
    apiGet<import("../settings/clearMemoryPlan").MemorySummary>(`/portfolios/${pid}/memory`),
  clearMemory: (pid: string, choice: import("../settings/clearMemoryPlan").ClearMemoryChoice) =>
    apiPost<import("../settings/clearMemoryPlan").ClearMemoryResult>(
      `/portfolios/${pid}/memory/clear`, choice),
  /** Talk First: the desk's active plan, or the last one that can be used again. */
  operatorPlan: (pid: string) =>
    apiGet<import("./types").OperatorPlanDoc>(`/${encodeURIComponent(pid)}/talk/plan`),
  approvePlan: (pid: string, plan: import("./types").PlanItems, chatId?: string | null, draftId?: string | null) =>
    apiPost<import("./types").OperatorPlan>(`/${encodeURIComponent(pid)}/talk/plan/approve`, {
      plan, chat_id: chatId ?? null, draft_id: draftId ?? null,
    }),
  withdrawPlan: (pid: string, planId: string) =>
    apiPost<{ withdrawn: boolean; plan_id: string }>(`/${encodeURIComponent(pid)}/talk/plan/withdraw`, { plan_id: planId }),
  reactivatePlan: (pid: string, planId: string) =>
    apiPost<import("./types").OperatorPlan>(`/${encodeURIComponent(pid)}/talk/plan/reactivate`, { plan_id: planId }),
  /* Talk First chats. A turn answers when the PM has; poll talkProgress meanwhile. */
  startTalk: (pid: string) =>
    apiPost<import("./types").TalkStart>(`/${encodeURIComponent(pid)}/talk`, {}),
  talk: (pid: string, chatId: string) =>
    apiGet<import("./types").TalkChat>(`/${encodeURIComponent(pid)}/talk/${encodeURIComponent(chatId)}`),
  talkProgress: (pid: string, chatId: string) =>
    apiGet<import("./types").TalkProgress>(`/${encodeURIComponent(pid)}/talk/${encodeURIComponent(chatId)}/progress`),
  talkTurn: (pid: string, chatId: string, message: string) =>
    apiPost<import("./types").TalkRecord>(`/${encodeURIComponent(pid)}/talk/${encodeURIComponent(chatId)}/turn`, { message }),
  talkPlanDraft: (pid: string, chatId: string) =>
    apiPost<import("./types").PlanDraft>(`/${encodeURIComponent(pid)}/talk/${encodeURIComponent(chatId)}/plan-draft`, {}),
  mission: (pid: string) => apiGet<import("./mission").MissionView>(`/${pid}/mission`),
  restartMission: (pid: string) =>
    apiPost<import("./mission").MissionView>(`/${pid}/mission/restart`, {}),
  /** One AI interview call; reads only. Owner applies via updateConfig. */
  proposeDnaSettings: (pid: string, strategyDna: string) =>
    apiPost<import("../settings/dnaProposal").DnaProposal>(
      `/portfolios/${pid}/dna/proposal`, { strategy_dna: strategyDna }),
  dnaAlignment: (pid: string) =>
    apiGet<import("../settings/dnaProposal").DnaAlignment>(`/portfolios/${pid}/dna/alignment`),
  interviewMandate: (mandate: string, startingCapital: number) =>
    api.interviewMandate(mandate, startingCapital),
  birthPortfolio: (body: {
    id: string;
    starting_capital: number;
    mandate?: string;
    interview?: import("../../lib/types").MandateInterview;
    name?: string;
    incubate?: boolean;
    ai_model?: string;
  }) => api.birthPortfolio(body),
  pmModels: () => api.pmModels(),
  forkPortfolio: (
    parentId: string,
    body: {
      new_id: string;
      starting_capital: number;
      mandate_tweak?: string;
      incubate?: boolean;
    },
  ) => api.forkPortfolio(parentId, body),
  lifecycle: (
    pid: string,
    action: "promote" | "pause" | "resume" | "retire",
  ) => api.lifecycle(pid, action),
  recapitalize: (pid: string, amount: number, note = "") =>
    api.recapitalize(pid, amount, note),
  renamePortfolio: (pid: string, name: string) => api.renamePortfolio(pid, name),
  deletePortfolio: (pid: string) => api.deletePortfolio(pid),

  /* Phase 2 §8 contracts (Stage 1 backend) */
  statusVector: () => apiGet<StatusVector>("/fleet/status-vector"),
  obligations: () => apiGet<ObligationsDoc>("/fleet/obligations"),
  systemEvents: async (since?: string, limit = 60): Promise<SystemEvent[]> => {
    const doc = await apiGet<{ generated_at: string; events: SystemEvent[] }>(
      `/system/events?limit=${limit}${since ? `&since=${encodeURIComponent(since)}` : ""}`,
    );
    return doc.events ?? [];
  },
  executePreview: (pid: string, acceptedProposalIds: string[], mode = "full") =>
    apiPost<PreviewResult>(
      `/${pid}/execute/preview${mode !== "full" ? `?mode=${mode}` : ""}`,
      {
      accepted_proposal_ids: acceptedProposalIds,
      },
    ),
  readDecisions: (pid: string, mode = "full") =>
    apiGet<DecisionsDoc>(`/${pid}/analyze/decisions${mode !== "full" ? `?mode=${mode}` : ""}`),
  recordDecisions: (
    pid: string,
    decisions: Record<string, OperatorDecision | null>,
    mode = "full",
  ) =>
    apiPost<DecisionsDoc>(
      `/${pid}/analyze/decisions${mode !== "full" ? `?mode=${mode}` : ""}`,
      { decisions },
    ),
  /** Discard Run: throw away the whole waiting batch. Nothing executes. */
  discardRun: (pid: string, expectedTraceId: string, mode = "full") =>
    apiPost<{ discarded: boolean; trace_id: string }>(
      `/${pid}/analyze/discard${mode !== "full" ? `?mode=${mode}` : ""}`,
      { expected_trace_id: expectedTraceId },
    ),
  /** Execute needs the HTTP status preserved: 409 is the slot-conflict
   *  semantic (claimed elsewhere, nothing double-executed), not a generic error. */
  execute: async (
    pid: string,
    selectedProposalIds: string[],
    rejected: RejectedItem[],
    mode = "full",
    allowClosed = false,
    passedProposalIds: string[] = [],
  ): Promise<{ status: number; body: ExecuteResult & { detail?: string } }> => {
    const res = await fetch(`/api/${pid}/execute${mode !== "full" ? `?mode=${mode}` : ""}`, {
      method: "POST",
      headers: { "Content-Type": "application/json", "X-MCR-Operator-Request": "1" },
      body: JSON.stringify({
        selected_proposal_ids: selectedProposalIds,
        rejected,
        ...(passedProposalIds.length ? { passed: passedProposalIds } : {}),
        allow_closed: allowClosed,
      }),
    });
    let body: ExecuteResult & { detail?: string };
    try {
      body = await res.json();
    } catch (e) {
      console.error("[control-room] execute response was not JSON:", e);
      body = { executed: 0, detail: `${res.status} ${res.statusText}` };
    }
    return { status: res.status, body };
  },
};
