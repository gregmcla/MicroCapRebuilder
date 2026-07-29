/** Top bar — 48px mission control strip.
 *  Left: logo | portfolio switcher | equity | day P&L
 *  Center: market indices (condensed)
 *  Right: ANALYZE | EXECUTE | UPDATE | SCAN | LOGS | CLOSE ALL | mode
 */

import { useState } from "react";
import { useQueryClient } from "@tanstack/react-query";
import type { PortfolioState } from "../lib/types";
import { usePortfolioStore, useUIStore, useBriefStore, useAnalysisStore } from "../lib/store";
import { api } from "../lib/api";
import { toast, errMessage } from "../lib/toast";
import { useMarketIndices } from "../hooks/useMarketIndices";
import FreshnessIndicator from "./FreshnessIndicator";
import PortfolioSwitcher from "./PortfolioSwitcher";
import PortfolioSettingsModal from "./PortfolioSettingsModal";
import IntelligenceBrief from "./IntelligenceBrief";
import GScottLogo from "./GScottLogo";
import { UpdateButton, ScanButton, AnalyzeExecute } from "./CommandBar";
import BuyModal from "./BuyModal";
import { Button, FlashValue } from "./ui";

// ── Shared ─────────────────────────────────────────────────────────────────────

function VDivider() {
  return (
    <div
      style={{
        width: "1px",
        height: "24px",
        background: "var(--border-1)",
        flexShrink: 0,
        opacity: 0.5,
      }}
    />
  );
}

// ── Market indices (condensed — no sparklines) ─────────────────────────────────

function IndexPill({ label, value, changePct, isVix }: {
  label: string; value: number; changePct: number; isVix?: boolean;
}) {
  const up = changePct >= 0;
  // VIX rising = fear increasing = bad → invert sentiment colors
  const color = isVix
    ? (up ? "var(--loss)" : "var(--profit)")
    : (up ? "var(--profit)" : "var(--loss)");
  return (
    <div className="flex items-baseline gap-1.5 px-3">
      <span
        style={{
          fontSize: "9px",
          textTransform: "uppercase",
          letterSpacing: "0.08em",
          // VIX label in amber — signals it's a fear gauge not a price index
          color: isVix ? "var(--amber)" : "var(--color-text-muted)",
          fontFamily: "var(--font-sans)",
        }}
      >
        {label}
      </span>
      <span
        className="font-mono tabular-nums"
        style={{
          fontSize: "12px",
          // VIX value also in amber (subdued) to reinforce it's a different register
          color: isVix ? "rgba(251,191,36,0.65)" : "var(--color-text-2)",
          letterSpacing: "-0.01em",
        }}
      >
        {value.toLocaleString(undefined, { minimumFractionDigits: 2, maximumFractionDigits: 2 })}
      </span>
      <span
        className="font-mono tabular-nums font-semibold"
        style={{ fontSize: "10px", color }}
      >
        {up ? "+" : ""}{changePct.toFixed(2)}%
      </span>
    </div>
  );
}

function MarketIndices() {
  const { data, isError } = useMarketIndices();
  const items = [
    { key: "sp500" as const,       label: "S&P",  isVix: false },
    { key: "russell2000" as const, label: "RUT",  isVix: false },
    { key: "vix" as const,         label: "VIX",  isVix: true  },
  ];
  return (
    <div className="flex items-center">
      {items.map(({ key, label, isVix }, i) => {
        const d = data?.[key];
        return (
          <div key={key} className="flex items-center">
            {i > 0 && <VDivider />}
            {!d || isError ? (
              <div className="flex items-baseline gap-1.5 px-3">
                <span style={{ fontSize: "9px", textTransform: "uppercase", letterSpacing: "0.08em", color: isVix ? "var(--amber)" : "var(--color-text-muted)" }}>{label}</span>
                <span style={{ fontSize: "12px", color: "var(--color-text-muted)", fontFamily: "var(--font-mono)" }}>—</span>
              </div>
            ) : (
              <IndexPill label={label} value={d.value} changePct={d.change_pct} isVix={isVix} />
            )}
          </div>
        );
      })}
    </div>
  );
}

// ── Portfolio equity + day P&L (inline in TopBar) ─────────────────────────────

function PortfolioStats({ state }: { state: PortfolioState | undefined }) {
  if (!state) return null;
  const equity = state.total_equity ?? 0;
  const regularPnl = state.regular_session_pnl ?? state.day_pnl ?? 0;
  const ahPnl = state.extended_hours_pnl ?? 0;
  const session = state.session_status ?? "regular_hours";
  const dayColor = regularPnl >= 0 ? "var(--color-profit)" : "var(--color-loss)";
  const sign = regularPnl >= 0 ? "+" : "";
  const showAh = (session === "after_hours" || session === "pre_market") && ahPnl !== 0;
  const ahColor = ahPnl >= 0 ? "var(--color-profit)" : "var(--color-loss)";
  const ahSign = ahPnl >= 0 ? "+" : "";
  const ahLabel = session === "pre_market" ? "PRE" : "AH";

  return (
    <div className="flex items-baseline gap-2 px-3 shrink-0">
      <span
        className="font-mono tabular-nums font-medium"
        style={{ fontSize: "14px", color: "var(--color-text-3)", letterSpacing: "-0.02em" }}
      >
        ${equity.toLocaleString(undefined, { maximumFractionDigits: 0 })}
      </span>
      <FlashValue
        value={Math.round(regularPnl)}
        className="font-mono tabular-nums font-semibold"
        style={{ fontSize: "11px", color: dayColor }}
        title="Regular-session P&L (9:30–4:00 ET)"
      >
        {sign}${Math.abs(regularPnl).toLocaleString(undefined, { maximumFractionDigits: 0 })}
      </FlashValue>
      {showAh && (
        <span
          className="font-mono tabular-nums"
          style={{ fontSize: "10px", color: ahColor, opacity: 0.7 }}
          title={`Extended-hours P&L (${ahLabel === "PRE" ? "pre-market" : "after-hours"})`}
        >
          ({ahSign}${Math.abs(ahPnl).toLocaleString(undefined, { maximumFractionDigits: 0 })} {ahLabel})
        </span>
      )}
    </div>
  );
}

// ── Emergency close ────────────────────────────────────────────────────────────

function EmergencyClose({ positions }: { positions: PortfolioState["positions"] }) {
  const queryClient = useQueryClient();
  const portfolioId = usePortfolioStore((s) => s.activePortfolioId);
  const [showConfirm, setShowConfirm] = useState(false);
  const [closing, setClosing] = useState(false);

  const handleClose = async () => {
    setClosing(true);
    setShowConfirm(false);
    try {
      const res = await api.closeAll(portfolioId);
      queryClient.invalidateQueries({ queryKey: ["portfolioState"] });
      toast.success(
        "Positions closed",
        res.message ?? `Closed ${res.closed} position${res.closed === 1 ? "" : "s"}`,
      );
    } catch (e) {
      toast.error("Close all failed", errMessage(e));
    } finally {
      setClosing(false);
    }
  };

  if (!positions || positions.length === 0) return null;
  const totalValue = positions.reduce((sum, p) => sum + p.market_value, 0);

  return (
    <>
      <button
        onClick={() => setShowConfirm(true)}
        disabled={closing}
        className="inline-flex items-center justify-center px-2.5 rounded transition-all disabled:opacity-50"
        style={{
          height: "26px",
          fontSize: "10px",
          fontWeight: 600,
          letterSpacing: "0.06em",
          border: "1px solid rgba(248,113,113,0.25)",
          background: "transparent",
          color: "rgba(248,113,113,0.6)",
          cursor: "pointer",
        }}
        onMouseEnter={(e) => {
          (e.currentTarget as HTMLButtonElement).style.borderColor = "rgba(248,113,113,0.5)";
          (e.currentTarget as HTMLButtonElement).style.color = "var(--color-loss)";
        }}
        onMouseLeave={(e) => {
          (e.currentTarget as HTMLButtonElement).style.borderColor = "rgba(248,113,113,0.25)";
          (e.currentTarget as HTMLButtonElement).style.color = "rgba(248,113,113,0.6)";
        }}
      >
        {closing ? "..." : "CLOSE ALL"}
      </button>
      {showConfirm && (
        <div className="fixed inset-0 bg-black/50 flex items-center justify-center z-50">
          <div className="bg-bg-elevated border border-border rounded-lg p-4 max-w-md">
            <h3 className="text-sm font-semibold text-loss mb-2">Emergency Close All Positions?</h3>
            <p className="text-xs text-text-muted mb-3">
              You sure, sweetheart? GScott will close everything if that's what you need. I've got you.
            </p>
            <div className="bg-bg-surface rounded p-2 mb-3 max-h-32 overflow-y-auto">
              <div className="text-xs space-y-1">
                {positions.map((p) => (
                  <div key={p.ticker} className="flex justify-between items-center">
                    <span className="font-semibold">{p.ticker}</span>
                    <span className="text-text-muted">
                      {p.shares} @ ${p.current_price.toFixed(2)} = ${p.market_value.toFixed(2)}
                      <span className={p.unrealized_pnl >= 0 ? "text-profit ml-1" : "text-loss ml-1"}>
                        ({p.unrealized_pnl >= 0 ? "+" : ""}{p.unrealized_pnl_pct.toFixed(1)}%)
                      </span>
                    </span>
                  </div>
                ))}
                <div className="border-t border-border mt-2 pt-1 flex justify-between font-semibold">
                  <span>Total</span><span>${totalValue.toFixed(2)}</span>
                </div>
              </div>
            </div>
            <div className="flex justify-end gap-2">
              <Button variant="secondary" size="sm" onClick={() => setShowConfirm(false)}>
                Cancel
              </Button>
              <Button variant="danger" size="sm" onClick={handleClose}>
                Yes, Close All
              </Button>
            </div>
          </div>
        </div>
      )}
    </>
  );
}

// ── Mode toggle ────────────────────────────────────────────────────────────────

function ModeToggle({ paperMode }: { paperMode: boolean }) {
  const queryClient = useQueryClient();
  const portfolioId = usePortfolioStore((s) => s.activePortfolioId);
  const [showConfirm, setShowConfirm] = useState(false);
  const [toggling, setToggling] = useState(false);

  const handleToggle = async () => {
    setToggling(true);
    setShowConfirm(false);
    try {
      const res = await api.toggleMode(portfolioId);
      queryClient.invalidateQueries({ queryKey: ["portfolioState"] });
      toast.success(res.paper_mode ? "Switched to PAPER" : "Switched to LIVE", res.message);
    } catch (e) {
      toast.error("Mode switch failed", errMessage(e));
    } finally {
      setToggling(false);
    }
  };

  const targetMode = paperMode ? "LIVE" : "PAPER";

  return (
    <>
      <button
        onClick={() => setShowConfirm(true)}
        disabled={toggling}
        className="inline-flex items-center gap-1.5 px-2.5 rounded-full transition-all disabled:opacity-40 cursor-pointer"
        style={{
          height: "22px",
          fontSize: "9px",
          fontWeight: 700,
          letterSpacing: "0.08em",
          background: paperMode ? "rgba(255,255,255,0.03)" : "rgba(34,197,94,0.10)",
          border: paperMode ? "1px solid rgba(255,255,255,0.08)" : "1px solid rgba(34,197,94,0.30)",
          color: paperMode ? "var(--color-text-secondary)" : "#22c55e",
        }}
      >
        {!paperMode && (
          <span
            style={{
              width: "5px",
              height: "5px",
              borderRadius: "50%",
              background: "#22c55e",
              flexShrink: 0,
              boxShadow: "0 0 5px #22c55e",
            }}
            className="animate-pulse"
          />
        )}
        {toggling ? "..." : paperMode ? "PAPER" : "LIVE"}
      </button>
      {showConfirm && (
        <div className="fixed inset-0 bg-black/50 flex items-center justify-center z-50">
          <div className="bg-bg-elevated border border-border rounded-lg p-4 max-w-sm">
            <h3 className="text-sm font-semibold text-text-primary mb-2">Switch to {targetMode} Mode?</h3>
            <p className="text-xs text-text-muted mb-4">
              {targetMode === "LIVE"
                ? "This will enable LIVE trading with real money. Are you sure?"
                : "This will switch to paper trading mode (simulated)."}
            </p>
            <div className="flex gap-2 justify-end">
              <Button variant="secondary" size="sm" onClick={() => setShowConfirm(false)}>
                Cancel
              </Button>
              <Button
                variant={targetMode === "LIVE" ? "danger" : "warning"}
                size="sm"
                onClick={handleToggle}
              >
                Switch to {targetMode}
              </Button>
            </div>
          </div>
        </div>
      )}
    </>
  );
}

// ── Logs button ────────────────────────────────────────────────────────────────

function LogsButton() {
  const portfolioId = usePortfolioStore((s) => s.activePortfolioId);
  const setPortfolio = usePortfolioStore((s) => s.setPortfolio);
  const isActive = portfolioId === "logs";

  return (
    <button
      onClick={() => setPortfolio(isActive ? "overview" : "logs")}
      className="inline-flex items-center justify-center px-2.5 rounded transition-all"
      style={{
        height: "26px",
        fontSize: "10px",
        fontWeight: 600,
        letterSpacing: "0.06em",
        fontFamily: "var(--font-mono)",
        border: isActive
          ? "1px solid var(--color-accent-border)"
          : "1px solid var(--color-border-1)",
        background: isActive ? "var(--color-accent-dim)" : "transparent",
        color: isActive ? "var(--color-accent-bright)" : "var(--color-text-secondary)",
        cursor: "pointer",
      }}
      onMouseEnter={(e) => {
        if (!isActive) {
          (e.currentTarget as HTMLButtonElement).style.borderColor = "var(--color-border-hover)";
          (e.currentTarget as HTMLButtonElement).style.color = "var(--color-text-2)";
        }
      }}
      onMouseLeave={(e) => {
        if (!isActive) {
          (e.currentTarget as HTMLButtonElement).style.borderColor = "var(--color-border-1)";
          (e.currentTarget as HTMLButtonElement).style.color = "var(--color-text-secondary)";
        }
      }}
    >
      LOGS
    </button>
  );
}

// ── Buy button ─────────────────────────────────────────────────────────────────

function BuyButton() {
  const [showModal, setShowModal] = useState(false);
  return (
    <>
      <button
        onClick={() => setShowModal(true)}
        className="inline-flex items-center gap-1.5 font-semibold tracking-widest uppercase transition-all duration-150 rounded-[6px] border border-emerald-400/40 bg-emerald-400/[0.07] text-emerald-400 hover:border-emerald-400/70 hover:bg-emerald-400/[0.13]"
        style={{ fontSize: "10px", padding: "4px 10px", letterSpacing: "0.1em" }}
      >
        + BUY
      </button>
      {showModal && <BuyModal onClose={() => setShowModal(false)} />}
    </>
  );
}

// ── Main TopBar ────────────────────────────────────────────────────────────────

export default function TopBar({
  state,
  isLoading,
}: {
  state: PortfolioState | undefined;
  isLoading: boolean;
}) {
  const [showSettings, setShowSettings] = useState(false);
  const [logoAnimKey, setLogoAnimKey]   = useState(0);
  const briefOpen = useBriefStore(s => s.briefOpen);
  const briefInitialTab = useBriefStore(s => s.briefInitialTab);
  const briefInitialTradeId = useBriefStore(s => s.briefInitialTradeId);
  const briefInitialProposalId = useBriefStore(s => s.briefInitialProposalId);
  const briefInitialTraceId = useBriefStore(s => s.briefInitialTraceId);
  const briefInitialTicker = useBriefStore(s => s.briefInitialTicker);
  const openBrief = useBriefStore(s => s.openBrief);
  const closeBrief = useBriefStore(s => s.closeBrief);
  const isOverviewOrLogs = !state;
  const activePortfolioId = usePortfolioStore((s) => s.activePortfolioId);

  const theme = useUIStore((s) => s.theme);
  const toggleTheme = useUIStore((s) => s.toggleTheme);
  // These must be at the top level — not inside JSX conditionals — to satisfy React's rules of hooks.
  const isBuysOnlyRunning = useAnalysisStore(
    (s) => s.portfolioAnalyses[activePortfolioId]?.buys_only?.status === "running"
  );
  const isSellsOnlyRunning = useAnalysisStore(
    (s) => s.portfolioAnalyses[activePortfolioId]?.sells_only?.status === "running"
  );

  const actionButtons = (
    <>
      {Object.keys(state?.stale_alerts ?? {}).length > 0 && (
        <span
          title="Current holdings with at least 2 consecutive failed quote refreshes"
          style={{ fontSize: "9px", color: "var(--color-warning)", letterSpacing: "0.04em", fontWeight: 600 }}
        >
          ⚠ {Object.keys(state!.stale_alerts).length}
        </span>
      )}
      {(state?.price_failures.length ?? 0) > 0 && (
        <span style={{ fontSize: "9px", color: "var(--color-loss)", letterSpacing: "0.04em" }}>
          {state!.price_failures.length} failed
        </span>
      )}
      {isLoading && (
        <span className="animate-pulse-slow" style={{ fontSize: "9px", color: "var(--color-text-muted)" }}>
          syncing
        </span>
      )}
      {!isOverviewOrLogs && (
        <>
          <UpdateButton />
          <ScanButton />
          <BuyButton />
          <div style={{ width: "1px", height: "18px", background: "var(--border-1)", flexShrink: 0 }} />
          <AnalyzeExecute />
          {/* ANALYZE BUYS — fires a buys-only analyze for the active portfolio */}
          <button
            onClick={() => {
              useAnalysisStore.getState().setActiveMode("buys_only");
              useAnalysisStore.getState().runAnalysis("buys_only");
            }}
            disabled={isBuysOnlyRunning}
            className="inline-flex items-center gap-1.5 font-semibold tracking-wide uppercase transition-all duration-150 rounded-[6px] disabled:opacity-40 disabled:cursor-not-allowed border border-[var(--accent)]/40 bg-[var(--accent)]/[0.08] text-[var(--accent)] hover:border-[var(--accent)]/70 hover:bg-[var(--accent)]/[0.14]"
            style={{ fontSize: "10px", height: "28px", padding: "0 9px", whiteSpace: "nowrap" }}
            title="Analyze only — propose buys with current cash, ignore sell decisions"
          >
            {isBuysOnlyRunning ? "ANALYZING BUYS…" : "ANALYZE BUYS"}
          </button>

          {/* ANALYZE SELLS — fires a sells-only analyze for the active portfolio */}
          <button
            onClick={() => {
              useAnalysisStore.getState().setActiveMode("sells_only");
              useAnalysisStore.getState().runAnalysis("sells_only");
            }}
            disabled={isSellsOnlyRunning}
            className="inline-flex items-center gap-1.5 font-semibold tracking-wide uppercase transition-all duration-150 rounded-[6px] disabled:opacity-40 disabled:cursor-not-allowed border border-[var(--accent)]/40 bg-[var(--accent)]/[0.08] text-[var(--accent)] hover:border-[var(--accent)]/70 hover:bg-[var(--accent)]/[0.14]"
            style={{ fontSize: "10px", height: "28px", padding: "0 9px", whiteSpace: "nowrap" }}
            title="Analyze only — evaluate existing positions for sells, no new buys"
          >
            {isSellsOnlyRunning ? "ANALYZING SELLS…" : "ANALYZE SELLS"}
          </button>
          <div style={{ width: "1px", height: "18px", background: "var(--border-1)", flexShrink: 0 }} />
        </>
      )}
      <LogsButton />
      {state && <EmergencyClose positions={state.positions} />}
      {state && <ModeToggle paperMode={state.paper_mode} />}
      <button
        onClick={toggleTheme}
        aria-label="Toggle light/dark theme"
        title={`Switch to ${theme === "dark" ? "light" : "dark"} mode`}
        className="inline-flex items-center justify-center rounded transition-all"
        style={{
          width: "26px", height: "26px",
          fontSize: "12px",
          border: "1px solid var(--border-1)",
          background: "transparent",
          color: "var(--text-1)",
          cursor: "pointer",
        }}
        onMouseEnter={(e) => {
          (e.currentTarget as HTMLElement).style.borderColor = "var(--border-2)";
          (e.currentTarget as HTMLElement).style.color = "var(--text-3)";
        }}
        onMouseLeave={(e) => {
          (e.currentTarget as HTMLElement).style.borderColor = "var(--border-1)";
          (e.currentTarget as HTMLElement).style.color = "var(--text-1)";
        }}
      >
        {theme === "dark" ? "☀" : "☾"}
      </button>
    </>
  );

  return (
    <header
      className="shrink-0 topbar-root"
      style={{
        background: "linear-gradient(180deg, var(--surface-1), var(--void))",
        borderBottom: "1px solid rgba(124,92,252,0.12)",
      }}
    >
      {/* Row 1: Logo + switcher + (desktop: stats + indices + buttons) */}
      <div className="flex items-center overflow-visible" style={{ height: "48px" }}>
        <button
          onClick={() => {
            usePortfolioStore.getState().setPortfolio("overview");
            setLogoAnimKey(k => k + 1);
          }}
          className="flex items-center justify-center hover:opacity-70 transition-opacity shrink-0"
          style={{ height: "48px", padding: "0 16px 0 14px", cursor: "pointer" }}
        >
          <GScottLogo height={34} animKey={logoAnimKey} />
        </button>

        <VDivider />

        <div className="flex items-center gap-2 shrink-0 px-3">
          <PortfolioSwitcher />
          {/* Intelligence Brief button — shown for any non-overview portfolio */}
          {!isOverviewOrLogs && (
            <button
              onClick={() => openBrief()}
              aria-label="Open intelligence brief"
              title="Portfolio Intelligence Brief"
              style={{
                background: "none",
                border: "1px solid var(--border-1)",
                borderRadius: "4px",
                color: "var(--color-text-muted)",
                cursor: "pointer",
                width: "20px", height: "20px",
                display: "flex", alignItems: "center", justifyContent: "center",
                fontSize: "11px", lineHeight: 1, transition: "all 0.15s",
              }}
              onMouseEnter={(e) => {
                (e.currentTarget as HTMLElement).style.color = "var(--accent)";
                (e.currentTarget as HTMLElement).style.borderColor = "var(--accent)";
              }}
              onMouseLeave={(e) => {
                (e.currentTarget as HTMLElement).style.color = "var(--color-text-muted)";
                (e.currentTarget as HTMLElement).style.borderColor = "var(--border-1)";
              }}
            >
              ◈
            </button>
          )}
          {state?.ai_driven && (
            <button
              onClick={() => setShowSettings(true)}
              aria-label="Open strategy settings"
              title="Strategy DNA"
              style={{
                background: "none",
                border: "1px solid var(--border-1)",
                borderRadius: "4px",
                color: "var(--color-text-muted)",
                cursor: "pointer",
                width: "20px", height: "20px",
                display: "flex", alignItems: "center", justifyContent: "center",
                fontSize: "11px", lineHeight: 1, transition: "all 0.15s",
              }}
              onMouseEnter={(e) => {
                (e.currentTarget as HTMLElement).style.color = "var(--accent)";
                (e.currentTarget as HTMLElement).style.borderColor = "var(--accent)";
              }}
              onMouseLeave={(e) => {
                (e.currentTarget as HTMLElement).style.color = "var(--color-text-muted)";
                (e.currentTarget as HTMLElement).style.borderColor = "var(--border-1)";
              }}
            >
              ⚙
            </button>
          )}
        </div>

        {/* Desktop only: equity stats + market indices + buttons */}
        {state && (
          <div className="hidden-mobile flex items-center">
            <VDivider />
            <PortfolioStats state={state} />
            <div className="shrink-0 px-2"><FreshnessIndicator /></div>
          </div>
        )}

        {/* Market indices get PRIORITY — grow to center but never shrink, so
            SPX/NDX/RUT always show in full (audit: the benchmark row was being
            clipped to just the middle item when the buttons ate the space). The
            button toolbar (scrollable) absorbs any overflow instead. */}
        <div className="hidden-mobile grow shrink-0 flex justify-center items-center">
          <VDivider />
          <MarketIndices />
        </div>

        <div
          className="hidden-mobile flex items-center gap-1 px-2 min-w-0"
          style={{ overflowX: "auto", scrollbarWidth: "none" } as React.CSSProperties}
        >
          <VDivider />
          {actionButtons}
        </div>
      </div>

      {/* Row 2: mobile-only action button strip */}
      <div
        className="show-mobile flex items-center gap-2 px-3"
        style={{
          height: "36px",
          overflowX: "auto",
          scrollbarWidth: "none",
          borderTop: "1px solid rgba(124,92,252,0.08)",
          whiteSpace: "nowrap",
        } as React.CSSProperties}
      >
        {actionButtons}
      </div>

      {showSettings && state?.ai_driven && (
        <PortfolioSettingsModal onClose={() => setShowSettings(false)} />
      )}
      {briefOpen && activePortfolioId && !isOverviewOrLogs && (
        <IntelligenceBrief
          portfolioId={activePortfolioId}
          portfolioName={state?.config?.name as string ?? activePortfolioId}
          initialTab={briefInitialTab}
          initialTradeId={briefInitialTradeId}
          initialProposalId={briefInitialProposalId}
          initialTraceId={briefInitialTraceId}
          initialTicker={briefInitialTicker}
          onClose={closeBrief}
        />
      )}
    </header>
  );
}
