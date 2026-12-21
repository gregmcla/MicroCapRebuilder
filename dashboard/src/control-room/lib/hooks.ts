/** TanStack Query hooks for the Control Room. Polling cadences follow the
 *  prototype's honesty rules: status/obligations 5s, events 15s, books 30s,
 *  analyze progress 500ms only while a run is live. */

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { crApi } from "./api";

export function useStatusVector() {
  return useQuery({
    queryKey: ["cr", "status-vector"],
    queryFn: crApi.statusVector,
    refetchInterval: 5000,
    meta: { silentError: true },
  });
}

export function useObligations() {
  return useQuery({
    queryKey: ["cr", "obligations"],
    queryFn: crApi.obligations,
    refetchInterval: 5000,
    meta: { silentError: true },
  });
}

export function useSystemEvents() {
  return useQuery({
    queryKey: ["cr", "system-events"],
    queryFn: () => crApi.systemEvents(),
    refetchInterval: 15000,
    meta: { silentError: true },
  });
}

export function useSystemLogs() {
  return useQuery({
    queryKey: ["cr", "system-logs"],
    queryFn: crApi.systemLogs,
    staleTime: 60000,
    meta: { silentError: true },
  });
}

export function useOperatorHealth() {
  return useQuery({
    queryKey: ["cr", "operator-health"],
    queryFn: crApi.operatorHealth,
    refetchInterval: 60000,
    meta: { silentError: true },
  });
}

export function useMarketView() {
  return useQuery({
    queryKey: ["cr", "market-view"],
    queryFn: crApi.marketView,
    refetchInterval: 300000,
    meta: { silentError: true },
  });
}

export function useFleetHealth() {
  return useQuery({
    queryKey: ["cr", "fleet-health"],
    queryFn: crApi.fleetHealth,
    refetchInterval: 60000,
    meta: { silentError: true },
  });
}

/** Every recorded session of one desk. /state carries only the last 30, so the 3M, 6M and All ranges read this. */
export function useSnapshotHistory(pid: string | null) {
  return useQuery({
    queryKey: ["cr", "snapshot-history", pid],
    queryFn: () => crApi.snapshotHistory(pid!),
    enabled: !!pid,
    staleTime: 300000,
    meta: { silentError: true },
  });
}

export function useOverview() {
  return useQuery({
    queryKey: ["cr", "overview"],
    queryFn: crApi.overview,
    refetchInterval: 30000,
  });
}

export function useDigest(range = "3M") {
  return useQuery({
    queryKey: ["cr", "digest", range],
    queryFn: () => crApi.digest(range),
    staleTime: 45000,
  });
}

export function useDnaCluster(mode: "stated" | "measured", window = "all") {
  return useQuery({
    queryKey: ["cr", "dna-cluster", mode, window],
    queryFn: () => crApi.dnaCluster(mode, window),
    staleTime: 300000,
    meta: { silentError: true },
  });
}

export function useModelComparison(attribution: "sell" | "buy") {
  return useQuery({
    queryKey: ["cr", "model-comparison", attribution],
    queryFn: () => crApi.modelComparison(attribution),
    staleTime: 300000,
    meta: { silentError: true },
  });
}

export function usePortfolios() {
  return useQuery({
    queryKey: ["cr", "portfolios"],
    queryFn: crApi.portfolios,
    staleTime: 60000,
  });
}

export function useAllPortfolios() {
  return useQuery({
    queryKey: ["cr", "portfolios", "all"],
    queryFn: crApi.allPortfolios,
    staleTime: 30000,
  });
}

export function useDeskState(pid: string | null) {
  return useQuery({
    queryKey: ["cr", "state", pid],
    queryFn: () => crApi.state(pid!),
    enabled: !!pid,
    refetchInterval: 30000,
  });
}

export function useIndices() {
  return useQuery({
    queryKey: ["cr", "indices"],
    queryFn: crApi.indices,
    refetchInterval: 60000,
    meta: { silentError: true },
  });
}

export function useFactorEfficacy(pid: string | null) {
  return useQuery({
    queryKey: ["cr", "factor-efficacy", pid],
    queryFn: () => crApi.factorEfficacy(pid!),
    enabled: !!pid,
    staleTime: 300000,
    meta: { silentError: true },
  });
}

export function useJournal(pid: string | null) {
  return useQuery({
    queryKey: ["cr", "journal", pid],
    queryFn: () => crApi.journal(pid!),
    enabled: !!pid,
    staleTime: 60000,
  });
}

export function useDecisionsRecent(pid: string | null) {
  return useQuery({
    queryKey: ["cr", "decisions-recent", pid],
    queryFn: () => crApi.decisionsRecent(pid!),
    enabled: !!pid,
    staleTime: 60000,
    meta: { silentError: true },
  });
}

export function useLatestCall(pid: string | null) {
  return useQuery({
    queryKey: ["cr", "latest-call", pid],
    queryFn: () => crApi.latestCall(pid!),
    enabled: !!pid,
    staleTime: 60000,
    meta: { silentError: true },
  });
}

export function useDecisionTrace(pid: string | null, traceId: string | null) {
  return useQuery({
    queryKey: ["cr", "decision-trace", pid, traceId],
    queryFn: () => crApi.decisionTrace(pid!, traceId!),
    enabled: !!pid && !!traceId,
    staleTime: 300000,
  });
}

export function useTickerInfo(pid: string | null, ticker: string | null) {
  return useQuery({
    queryKey: ["cr", "ticker-info", pid, ticker],
    queryFn: () => crApi.tickerInfo(pid!, ticker!),
    enabled: !!pid && !!ticker,
    staleTime: 300000,
    meta: { silentError: true },
  });
}

export function usePositionRationale(pid: string | null, ticker: string | null) {
  return useQuery({
    queryKey: ["cr", "position-rationale", pid, ticker],
    queryFn: () => crApi.positionRationale(pid!, ticker!),
    enabled: !!pid && !!ticker,
    staleTime: 300000,
    meta: { silentError: true },
  });
}

export function usePositionChart(ticker: string | null, range: string) {
  return useQuery({
    queryKey: ["cr", "position-chart", ticker, range],
    queryFn: () => crApi.chart(ticker!, range),
    enabled: !!ticker,
    staleTime: 60000,
    meta: { silentError: true },
  });
}

export function useTickerDecisions(pid: string | null, ticker: string | null) {
  return useQuery({
    queryKey: ["cr", "ticker-decisions", pid, ticker],
    queryFn: () => crApi.decisionsByTicker(pid!, ticker!),
    enabled: !!pid && !!ticker,
    staleTime: 60000,
    meta: { silentError: true },
  });
}

export function useLineageSummary(pid: string | null, ticker: string | null) {
  return useQuery({
    queryKey: ["cr", "lineage-summary", pid, ticker],
    queryFn: () => crApi.lineageSummary(pid!, ticker!),
    enabled: !!pid && !!ticker,
    staleTime: 60000,
    meta: { silentError: true },
  });
}

export function usePortfolioRisk(pid: string | null) {
  return useQuery({
    queryKey: ["cr", "risk", pid],
    queryFn: () => crApi.risk(pid!),
    enabled: !!pid,
    staleTime: 60000,
    meta: { silentError: true },
  });
}

export function usePortfolioWarnings(pid: string | null) {
  return useQuery({
    queryKey: ["cr", "warnings", pid],
    queryFn: () => crApi.warnings(pid!),
    enabled: !!pid,
    staleTime: 60000,
    meta: { silentError: true },
  });
}

export function useWatchlist(pid: string | null) {
  return useQuery({
    queryKey: ["cr", "watchlist", pid],
    queryFn: () => crApi.watchlist(pid!),
    enabled: !!pid,
    staleTime: 300000,
    meta: { silentError: true },
  });
}

export function useScanStatus(pid: string | null) {
  return useQuery({
    queryKey: ["cr", "scan-status", pid],
    queryFn: () => crApi.scanStatus(pid!),
    enabled: !!pid,
    refetchInterval: 5000,
    meta: { silentError: true },
  });
}

export function useCandidateQuote(pid: string | null, ticker: string | null) {
  return useQuery({
    queryKey: ["cr", "candidate-quote", pid, ticker],
    queryFn: () => crApi.quote(pid!, ticker!),
    enabled: !!pid && !!ticker,
    staleTime: 60000,
    meta: { silentError: true },
  });
}

export function usePerformance(pid: string | null) {
  return useQuery({
    queryKey: ["cr", "performance", pid],
    queryFn: () => crApi.performance(pid!),
    enabled: !!pid,
    staleTime: 60000,
    meta: { silentError: true },
  });
}

export function useIntelligenceBrief(pid: string | null) {
  return useQuery({
    queryKey: ["cr", "intelligence-brief", pid],
    queryFn: () => crApi.intelligenceBrief(pid!),
    enabled: !!pid,
    staleTime: 60000,
    meta: { silentError: true },
  });
}

export function useDnaProfile(pid: string | null, window = "all") {
  return useQuery({
    queryKey: ["cr", "dna-profile", pid, window],
    queryFn: () => crApi.dnaProfile(pid!, window),
    enabled: !!pid,
    staleTime: 300000,
    meta: { silentError: true },
  });
}

export function useLineage(pid: string | null, ticker: string | null) {
  return useQuery({
    queryKey: ["cr", "lineage", pid, ticker],
    queryFn: () => crApi.lineage(pid!, ticker!),
    enabled: !!pid && !!ticker,
    staleTime: 60000,
    meta: { silentError: true },
  });
}

export function useTradeReviews(pid: string | null) {
  return useQuery({
    queryKey: ["cr", "trade-reviews", pid],
    queryFn: () => crApi.tradeReviews(pid!),
    enabled: !!pid,
    staleTime: 300000,
    meta: { silentError: true },
  });
}

export function usePending(
  pid: string | null,
  mode: "full" | "buys_only" | "sells_only" = "full",
) {
  return useQuery({
    queryKey: ["cr", "pending", pid, mode],
    queryFn: () => crApi.analyzePending(pid!, mode),
    enabled: !!pid,
    refetchInterval: 10000,
  });
}

export function useOperatorDecisions(pid: string | null, mode = "full") {
  return useQuery({
    queryKey: ["cr", "operator-decisions", pid, mode],
    queryFn: () => crApi.readDecisions(pid!, mode),
    enabled: !!pid,
    staleTime: 5000,
    meta: { silentError: true },
  });
}

/** 500ms poll while a run is live — the same cadence the AnalysisTheater uses. */
export function useAnalyzeProgress(
  pid: string | null,
  live: boolean,
  mode: "full" | "buys_only" | "sells_only" = "full",
  awaitingLaunch = false,
) {
  return useQuery({
    queryKey: ["cr", "analyze-progress", pid, mode],
    queryFn: () => crApi.analyzeProgress(pid!, mode),
    enabled: !!pid,
    refetchInterval: (query) =>
      live && (awaitingLaunch || query.state.data?.status === "running") ? 500 : 5000,
    meta: { silentError: true },
  });
}

/** The PM model choices (creation and Settings). Changes only with a release. */
export function usePmModels() {
  return useQuery({ queryKey: ["cr", "pm-models"], queryFn: () => crApi.pmModels(), staleTime: Infinity });
}

export function usePortfolioConfig(pid: string | null) {
  return useQuery({
    queryKey: ["cr", "config", pid],
    queryFn: () => crApi.config(pid!),
    enabled: !!pid,
    staleTime: 0,
  });
}

/** The desk's Strategy DNA versions, newest first (Settings, both views). */
export function useDnaHistory(pid: string | null) {
  return useQuery({
    queryKey: ["cr", "dna-history", pid],
    queryFn: () => crApi.dnaHistory(pid!),
    enabled: !!pid,
    staleTime: 0,
  });
}

export type HistoryLoad =
  | { status: "loading" }
  | { status: "error"; message: string }
  | { status: "ready"; entries: import("./types").DnaHistoryEntry[] };

export interface RestoreOutcome {
  version: number;
  rescan: boolean;
  /** The config was restored but its history line was not written. */
  historyError?: string;
}

const message = (error: unknown) => (error instanceof Error ? error.message : String(error));

/** State for the DNA history list in Settings, shared by both views: which
 *  version's restore confirm is open, the restore call and what it reported. */
export function useDnaHistoryController(pid: string) {
  const history = useDnaHistory(pid);
  const mutation = useDnaRestore(pid);
  const [confirming, setConfirming] = useState<number | null>(null);
  const [showAll, setShowAll] = useState(false);
  const [outcome, setOutcome] = useState<RestoreOutcome | null>(null);
  const load: HistoryLoad = history.isLoading
    ? { status: "loading" }
    : history.isError
      ? { status: "error", message: message(history.error) }
      : { status: "ready", entries: history.data?.entries ?? [] };
  return {
    load,
    confirming,
    showAll,
    setShowAll,
    outcome,
    pending: mutation.isPending,
    error: mutation.isError ? message(mutation.error) : null,
    ask: (version: number) => {
      mutation.reset();
      setOutcome(null);
      setConfirming(version);
    },
    cancel: () => {
      mutation.reset();
      setConfirming(null);
    },
    restore: (entry: import("./types").DnaHistoryEntry) =>
      mutation.mutate(entry, {
        onSuccess: (response) => {
          setConfirming(null);
          setOutcome({
            version: entry.version,
            rescan: response.rescan_queued !== false,
            historyError: response.dna_history_error,
          });
        },
      }),
    retry: () => {
      void history.refetch();
    },
  };
}

/** Restore a DNA version: its text and settings, through the validated config
 *  route with source "rollback". Refreshes what a Settings save refreshes. */
export function useDnaRestore(pid: string) {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (entry: import("./types").DnaHistoryEntry) =>
      crApi.updateConfig(pid, entry.rollback_changes, { source: "rollback" }),
    onSuccess: async () => {
      await Promise.all(
        [
          ["config", pid],
          ["dna-history", pid],
          ["dna-alignment", pid],
          ["state", pid],
          ["overview"],
          ["intelligence-brief", pid],
          ["dna-profile", pid],
          ["watchlist", pid],
          ["scan-status", pid],
          ["fleet-health"],
        ].map((key) => qc.invalidateQueries({ queryKey: ["cr", ...key] })),
      );
    },
  });
}

/** The desk's mission (return-target sprints). Off on most desks: {enabled: false}. */
export function useMission(pid: string) {
  return useQuery({
    queryKey: ["cr", "mission", pid],
    queryFn: () => crApi.mission(pid),
    refetchInterval: 30000,
    enabled: !!pid,
    meta: { silentError: true },
  });
}

/** Operator restart of a failed mission (a new sprint at current equity). */
export function useMissionRestart(pid: string) {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: () => crApi.restartMission(pid),
    onSuccess: (view) => {
      qc.setQueryData(["cr", "mission", pid], view);
      return qc.invalidateQueries({ queryKey: ["cr", "mission", pid] });
    },
  });
}

/** Talk First: the desk's run plan, polled with the desk state. */
export function useOperatorPlan(pid: string | null) {
  return useQuery({
    queryKey: ["cr", "operator-plan", pid],
    queryFn: () => crApi.operatorPlan(pid!),
    enabled: !!pid,
    refetchInterval: 30000,
    meta: { silentError: true },
  });
}

/** A Talk First chat's records. Turns refresh it when they settle; it polls
 *  only while the server says a turn is running (one sent from another tab). */
export function useTalkChat(pid: string, chatId: string | null) {
  return useQuery({
    queryKey: ["cr", "talk", pid, chatId],
    queryFn: () => crApi.talk(pid, chatId!),
    enabled: !!chatId,
    retry: false,
    refetchInterval: (query) => (query.state.data?.busy ? 2000 : false),
    meta: { silentError: true },
  });
}

/** The thinking summary of a turn in flight, every second while one runs. */
export function useTalkProgress(pid: string, chatId: string | null, running: boolean) {
  return useQuery({
    queryKey: ["cr", "talk-progress", pid, chatId],
    queryFn: () => crApi.talkProgress(pid, chatId!),
    enabled: !!chatId && running,
    refetchInterval: running ? 1000 : false,
    meta: { silentError: true },
  });
}

/** Withdraw the active plan, or use the last one again. */
export function usePlanAction(pid: string) {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: async ({ action, planId }: { action: "withdraw" | "reuse"; planId: string }): Promise<unknown> =>
      action === "withdraw" ? crApi.withdrawPlan(pid, planId) : crApi.reactivatePlan(pid, planId),
    onSettled: () => qc.invalidateQueries({ queryKey: ["cr", "operator-plan", pid] }),
  });
}

/** The Mandate gate's panel document (verdict counts, rows, last pass, estimate). */
export function useMandate(pid: string | null) {
  return useQuery({
    queryKey: ["cr", "mandate", pid],
    queryFn: () => crApi.mandate(pid!),
    enabled: !!pid,
    staleTime: 30000,
    meta: { silentError: true },
  });
}

/** The full pass's progress: every 2 s while it runs, every 30 s otherwise. */
export function useMandatePass(pid: string | null) {
  const qc = useQueryClient();
  return useQuery({
    queryKey: ["cr", "mandate-pass", pid],
    queryFn: async () => {
      const doc = await crApi.mandatePass(pid!);
      const before = qc.getQueryData<import("./types").MandatePassStatus>(["cr", "mandate-pass", pid]);
      if (before?.status === "running" && doc.status !== "running") {
        // The pass just ended: its verdicts, the board and the scan it started are new.
        void qc.invalidateQueries({ queryKey: ["cr", "mandate", pid] });
        void qc.invalidateQueries({ queryKey: ["cr", "watchlist", pid] });
        void qc.invalidateQueries({ queryKey: ["cr", "scan-status", pid] });
      }
      return doc;
    },
    enabled: !!pid,
    refetchInterval: (query) => (query.state.data?.status === "running" ? 2000 : 30000),
    meta: { silentError: true },
  });
}

export type MandateAction =
  | { kind: "pass" }
  | { kind: "override"; ticker: string; action: "in" | "out" | "clear" }
  | { kind: "judge"; ticker: string }
  | { kind: "pin"; ticker: string }
  | { kind: "unpin"; ticker: string };

/** Every action on the Mandate panel. A failure is thrown with the server's own
 *  words (the `detail` text), for the panel to show inline. */
export function useMandateActions(pid: string) {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: async (a: MandateAction): Promise<unknown> => {
      switch (a.kind) {
        case "pass":
          return crApi.startMandatePass(pid);
        case "override":
          return crApi.setMandateOverride(pid, a.ticker, a.action);
        case "judge":
          return crApi.judgeMandateName(pid, a.ticker);
        case "pin":
          return crApi.pinCore(pid, a.ticker);
        case "unpin":
          return crApi.unpinCore(pid, a.ticker);
      }
    },
    onSettled: async () => {
      await Promise.all(
        [["mandate", pid], ["mandate-pass", pid], ["watchlist", pid], ["scan-status", pid]].map((key) =>
          qc.invalidateQueries({ queryKey: ["cr", ...key] }),
        ),
      );
    },
  });
}
