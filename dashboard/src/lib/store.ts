/** Zustand store — shared UI state across components. */

import { create } from "zustand";
import type { AnalysisResult, Position } from "./types";
import { api } from "./api";
import { toast, errMessage } from "./toast";

// --- Portfolio Store ---

interface PortfolioStore {
  activePortfolioId: string;
  setPortfolio: (id: string) => void;
}

export const usePortfolioStore = create<PortfolioStore>((set) => ({
  activePortfolioId: "overview",
  setPortfolio: (id) => set({ activePortfolioId: id }),
}));

export type PortfolioAnalysisStatus =
  | "idle"
  | "running"
  | "complete"
  | "error"
  | "executing"
  | "executed";

export type AnalysisMode = "full" | "buys_only" | "sells_only";

export interface AnalysisSlot {
  status: PortfolioAnalysisStatus;
  result: AnalysisResult | null;
  error: string | null;
  analyzedAt: string | null;
}

// Backward-compat alias — older code referred to per-portfolio state by this name.
export type PortfolioAnalysisState = AnalysisSlot;

const emptySlot = (): AnalysisSlot => ({
  status: "idle",
  result: null,
  error: null,
  analyzedAt: null,
});

export type AnalysisSlots = Record<AnalysisMode, AnalysisSlot>;

const emptySlots = (): AnalysisSlots => ({
  full: emptySlot(),
  buys_only: emptySlot(),
  sells_only: emptySlot(),
});

interface AnalysisStore {
  // Current-portfolio view (auto-synced from portfolioAnalyses[activePortfolioId][activeMode])
  result: AnalysisResult | null;
  isAnalyzing: boolean;
  isExecuting: boolean;
  error: string | null;
  lastAnalyzedAt: string | null;

  // Per-portfolio per-mode analysis state (persists across navigation)
  portfolioAnalyses: Record<string, AnalysisSlots>;

  // The mode currently being viewed in the dashboard (UI state)
  activeMode: AnalysisMode;
  setActiveMode: (m: AnalysisMode) => void;

  runAnalysis: (mode?: AnalysisMode) => Promise<void>;
  runExecute: (mode?: AnalysisMode, selectedProposalIds?: string[]) => Promise<void>;
  setPortfolioAnalysis: (pid: string, mode: AnalysisMode, patch: Partial<AnalysisSlot>) => void;
  clearPortfolioAnalysis: (pid: string) => void;
  clearAllAnalyses: () => void;
  clear: () => void;
}

interface UIStore {
  /** Nonce: bump to ask the active layout (MatrixGrid) to open its ACTIONS
   *  tab. Replaces the old rightTab plumbing, which only the pre-terminal
   *  layout rendered — theater navigation was silently a no-op (2026-07-06). */
  actionsNav: number;
  requestActionsTab: () => void;
  selectedPosition: Position | null;
  selectPosition: (pos: Position | null) => void;
  activityOpen: boolean;
  toggleActivity: () => void;
  sidebarCollapsed: boolean;
  toggleSidebar: () => void;
  theme: "dark" | "light";
  toggleTheme: () => void;
}

export const useUIStore = create<UIStore>((set) => ({
  actionsNav: 0,
  requestActionsTab: () => set((s) => ({ actionsNav: s.actionsNav + 1, selectedPosition: null })),
  selectedPosition: null,
  selectPosition: (pos) => set({ selectedPosition: pos }),
  activityOpen: false,
  toggleActivity: () => set((s) => ({ activityOpen: !s.activityOpen })),
  sidebarCollapsed: (() => {
    const stored = localStorage.getItem("sidebar-collapsed");
    if (stored !== null) return stored === "true";
    return window.innerWidth < 1600;
  })(),
  toggleSidebar: () =>
    set((s) => {
      const next = !s.sidebarCollapsed;
      localStorage.setItem("sidebar-collapsed", String(next));
      return { sidebarCollapsed: next };
    }),
  theme: (() => {
    const stored = localStorage.getItem("gscott-theme");
    const t = (stored === "light" || stored === "dark") ? stored : "dark";
    document.documentElement.setAttribute("data-theme", t);
    return t;
  })() as "dark" | "light",
  toggleTheme: () =>
    set((s) => {
      const next = s.theme === "dark" ? "light" : "dark";
      localStorage.setItem("gscott-theme", next);
      document.documentElement.setAttribute("data-theme", next);
      return { theme: next };
    }),
}));

export const useAnalysisStore = create<AnalysisStore>((set, get) => {
  // Sync top-level `result`/`isAnalyzing`/`error`/`lastAnalyzedAt` to whatever
  // portfolio + mode is currently active, so consumers don't need to know about
  // the per-portfolio/per-mode map.
  const syncActive = () => {
    const pid = usePortfolioStore.getState().activePortfolioId;
    const mode = get().activeMode;
    const slot = get().portfolioAnalyses[pid]?.[mode];
    set({
      result: slot?.result ?? null,
      isAnalyzing: slot?.status === "running",
      isExecuting: slot?.status === "executing",
      error: slot?.error ?? null,
      lastAnalyzedAt: slot?.analyzedAt ?? null,
    });
  };

  // Rebind top-level view whenever the active portfolio changes.
  usePortfolioStore.subscribe((state, prev) => {
    if (state.activePortfolioId !== prev.activePortfolioId) syncActive();
  });

  const writeSlot = (pid: string, mode: AnalysisMode, patch: Partial<AnalysisSlot>) => {
    set((s) => {
      const portfolioSlots = s.portfolioAnalyses[pid] ?? emptySlots();
      const prev = portfolioSlots[mode];
      return {
        portfolioAnalyses: {
          ...s.portfolioAnalyses,
          [pid]: { ...portfolioSlots, [mode]: { ...prev, ...patch } },
        },
      };
    });
    syncActive();
  };

  return {
    result: null,
    isAnalyzing: false,
    isExecuting: false,
    error: null,
    lastAnalyzedAt: null,
    portfolioAnalyses: {},
    activeMode: "full",

    setActiveMode: (m: AnalysisMode) => {
      set({ activeMode: m });
      syncActive();
    },

    runAnalysis: async (mode: AnalysisMode = "full") => {
      const portfolioId = usePortfolioStore.getState().activePortfolioId;
      if (portfolioId === "overview") return;
      writeSlot(portfolioId, mode, { status: "running", error: null });
      try {
        const result = await api.analyze(portfolioId, mode, true);
        writeSlot(portfolioId, mode, {
          status: "complete",
          result,
          error: null,
          analyzedAt: new Date().toLocaleTimeString(),
        });
        const s = result.summary;
        toast.info(
          "Analysis complete",
          `${s.total_proposed} proposed · ${s.approved} approved${s.vetoed ? ` · ${s.vetoed} vetoed` : ""}`,
        );
      } catch (e) {
        writeSlot(portfolioId, mode, {
          status: "error",
          error: e instanceof Error ? e.message : "Analysis failed",
        });
        toast.error("Analysis failed", errMessage(e));
      }
    },

    runExecute: async (mode: AnalysisMode = "full", selectedProposalIds?: string[]) => {
      const portfolioId = usePortfolioStore.getState().activePortfolioId;
      if (portfolioId === "overview") return;
      const slot = get().portfolioAnalyses[portfolioId]?.[mode];
      if (!slot?.result?.summary.can_execute) return;
      const count =
        selectedProposalIds?.length ??
        (slot.result.approved.length + slot.result.modified.length);
      writeSlot(portfolioId, mode, { status: "executing", error: null });
      try {
        const res = await api.execute(portfolioId, mode, selectedProposalIds);
        if (res.retryable || res.blocked) {
          const pending = await api.analyzePending(portfolioId, mode);
          writeSlot(portfolioId, mode, {
            status: "complete",
            result: "summary" in pending ? pending : slot.result,
            error: res.message ?? "No trades executed; the batch remains available to retry.",
          });
          toast.warning(
            "Execution retry available",
            res.message ?? "Zero trades filled. Decisions and retryable proposals were retained.",
          );
          return;
        }
        if (res.executed === 0) {
          writeSlot(portfolioId, mode, {
            status: "error",
            result: null,
            error: res.message ?? "Zero trades executed; every proposal reached a terminal rejection.",
          });
          toast.error("Zero trades executed", res.message);
          return;
        }
        writeSlot(portfolioId, mode, {
          status: "executed",
          result: null,
          analyzedAt: null,
        });
        const n = res.executed ?? count;
        const detail = res.message ?? `${n} order${n === 1 ? "" : "s"} executed`;
        toast.success("Trades executed", detail);
      } catch (e) {
        writeSlot(portfolioId, mode, {
          status: "error",
          error: e instanceof Error ? e.message : "Execution failed",
        });
        toast.error("Execution failed", errMessage(e));
      }
    },

    setPortfolioAnalysis: writeSlot,

    clearPortfolioAnalysis: (pid) => {
      set((s) => {
        const { [pid]: _, ...rest } = s.portfolioAnalyses;
        void _;
        return { portfolioAnalyses: rest };
      });
      syncActive();
    },

    clearAllAnalyses: () => {
      set({ portfolioAnalyses: {} });
      syncActive();
    },

    clear: () => {
      set({ portfolioAnalyses: {} });
      syncActive();
    },
  };
});

interface FreshnessStore {
  timestamps: Record<string, number>;
  /** Set a key's freshness to an explicit point in time — an epoch-ms number
   *  or an ISO string (e.g. the server's `state.timestamp`). This is what
   *  actually reflects data age; prefer it over `updateTimestamp`. */
  setTimestamp: (key: string, at: number | string) => void;
  /** Stamps `key` with the current client clock. Only correct for actions
   *  that are themselves the freshness event (none currently) — for any
   *  fetched payload, use `setTimestamp` with the server's own timestamp. */
  updateTimestamp: (key: string) => void;
  getTimestamp: (key: string) => number | null;
  getStalenessSeverity: (key: string) => "fresh" | "stale" | "very-stale" | "critical";
  getTimeAgo: (key: string) => string;
}

export const useFreshnessStore = create<FreshnessStore>((set, get) => ({
  timestamps: {},
  setTimestamp: (key, at) =>
    set((state) => {
      const ms = typeof at === "number" ? at : new Date(at).getTime();
      if (Number.isNaN(ms)) return state;
      return { timestamps: { ...state.timestamps, [key]: ms } };
    }),
  updateTimestamp: (key) =>
    set((state) => ({
      timestamps: { ...state.timestamps, [key]: Date.now() },
    })),
  getTimestamp: (key) => get().timestamps[key] ?? null,
  getStalenessSeverity: (key) => {
    const timestamp = get().timestamps[key];
    if (!timestamp) return "critical";
    const ageMs = Date.now() - timestamp;
    const ageMin = ageMs / 60000;
    if (ageMin < 5) return "fresh";
    if (ageMin < 15) return "stale";
    if (ageMin < 60) return "very-stale";
    return "critical";
  },
  getTimeAgo: (key) => {
    const timestamp = get().timestamps[key];
    if (!timestamp) return "Never";
    const ageMs = Date.now() - timestamp;
    const ageSec = Math.floor(ageMs / 1000);
    if (ageSec < 60) return "Just now";
    const ageMin = Math.floor(ageSec / 60);
    if (ageMin < 60) return `${ageMin}m ago`;
    const ageHr = Math.floor(ageMin / 60);
    return `${ageHr}h ago`;
  },
}));

// ── Brief Store — controls Intelligence Brief open state globally ──────────

interface BriefStore {
  briefOpen: boolean;
  briefInitialTab: string;
  briefInitialTradeId: string | null;
  // Decision-trace deep-link: pass a proposal_id (pre-execute) or transaction's
  // source_proposal_id (post-execute). Resolved to a trace_id by the
  // /by_proposal/{id} endpoint when the DecisionsTab opens.
  briefInitialProposalId: string | null;
  // Direct trace_id when known (e.g. activity feed has source_trace_id on the
  // transaction). Skips the proposal_id lookup hop.
  briefInitialTraceId: string | null;
  // Ticker deep-link for Position Lineage (#17) — opens LineageTab on that ticker.
  briefInitialTicker: string | null;
  openBrief: (
    tab?: string,
    tradeId?: string | null,
    opts?: { proposalId?: string | null; traceId?: string | null; ticker?: string | null },
  ) => void;
  closeBrief: () => void;
}

export const useBriefStore = create<BriefStore>((set) => ({
  briefOpen: false,
  briefInitialTab: "performance",
  briefInitialTradeId: null,
  briefInitialProposalId: null,
  briefInitialTraceId: null,
  briefInitialTicker: null,
  openBrief: (tab = "performance", tradeId = null, opts = {}) =>
    set({
      briefOpen: true,
      briefInitialTab: tab,
      briefInitialTradeId: tradeId,
      briefInitialProposalId: opts.proposalId ?? null,
      briefInitialTraceId: opts.traceId ?? null,
      briefInitialTicker: opts.ticker ?? null,
    }),
  closeBrief: () =>
    set({
      briefOpen: false,
      briefInitialTradeId: null,
      briefInitialProposalId: null,
      briefInitialTraceId: null,
      briefInitialTicker: null,
    }),
}));
