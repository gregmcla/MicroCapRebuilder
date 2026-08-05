/** Overview page — shown when activePortfolioId === "overview". */

import { useMemo, useState, useRef, useEffect, lazy, Suspense } from "react";
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { useOverview, usePortfolios } from "../hooks/usePortfolios";
import { usePortfolioStore, useAnalysisStore } from "../lib/store";
import { api } from "../lib/api";
import { toast, errMessage } from "../lib/toast";
import { useCountUp } from "../hooks/useCountUp";
import type { PortfolioSummary, CrossPortfolioMover, ReviewedAction } from "../lib/types";
import type { ScanJobStatus } from "../lib/types";
import type { AnalysisSlots } from "../lib/store";
import HiringDesk from "./HiringDesk";
import { FlashValue, MilestoneBadge } from "./ui";
import {
  EquitySparkline,
  LoadingPane,
  SideHeader,
  SkeletonBlock,
} from "./Overview/presentational";
import { play } from "../lib/sounds";

const ConstellationMap = lazy(() => import("./ConstellationMap"));
const PerformanceChart = lazy(() => import("./PerformanceChart"));
const DnaClusterMap = lazy(() => import("./DnaClusterMap"));

// ---------------------------------------------------------------------------
// Scan-all types
// ---------------------------------------------------------------------------

interface ScanAllPortfolioResult {
  status: "running" | "complete" | "error";
  added: number;
  active: number;
  error: string | null;
}

interface ScanAllState {
  running: boolean;
  currentId: string | null;
  results: Record<string, ScanAllPortfolioResult>;
}

// ---------------------------------------------------------------------------
// Analyze-all types
// ---------------------------------------------------------------------------
// Per-portfolio analysis state lives in useAnalysisStore (shared across views).
// This local state only tracks the "in-progress Analyze All run" metadata.

interface AnalyzeAllState {
  running: boolean;
  currentId: string | null;
}

type SortKey = "day_pnl" | "total_return_pct" | "equity" | "deployed_pct" | "name";
type ViewMode = "grid" | "map" | "chart" | "dna";

// ---------------------------------------------------------------------------
// Helpers
// ---------------------------------------------------------------------------

function pnlColor(v: number) {
  return v > 0 ? "var(--green)" : v < 0 ? "var(--red)" : "var(--text-2)";
}

function fmt$(v: number, decimals = 0) {
  return `${v >= 0 ? "+" : ""}$${Math.abs(v).toLocaleString(undefined, {
    minimumFractionDigits: decimals,
    maximumFractionDigits: decimals,
  })}`;
}

function fmtPct(v: number, decimals = 1) {
  return `${v >= 0 ? "+" : ""}${v.toFixed(decimals)}%`;
}

/** Box-shadow glow — lowered thresholds so they actually show. */
function cardGlow(returnPct: number): string {
  if (returnPct >= 15)  return "0 0 22px 3px rgba(52,211,153,0.30), 0 0 8px 1px rgba(52,211,153,0.20)";
  if (returnPct >= 5)   return "0 0 14px 2px rgba(52,211,153,0.18), 0 0 4px 1px rgba(52,211,153,0.10)";
  if (returnPct >= 1.5) return "0 0 8px 1px rgba(52,211,153,0.10)";
  if (returnPct <= -8)  return "0 0 14px 2px rgba(248,113,113,0.20), 0 0 4px 1px rgba(248,113,113,0.12)";
  if (returnPct <= -2)  return "0 0 8px 1px rgba(248,113,113,0.10)";
  return "none";
}

// ---------------------------------------------------------------------------
// Equity sparkline — standalone visible strip
// ---------------------------------------------------------------------------

// EquitySparkline, SideHeader, LoadingPane, SkeletonBlock extracted to
// ./Overview/presentational.tsx (Fix 18).

// ---------------------------------------------------------------------------
// Aggregate header bar
// ---------------------------------------------------------------------------

/**
 * Dedicated aggregate-stats band shown directly beneath the top bar.
 * Summarizes all active portfolios at readable size (the top bar keeps the
 * compact Day P&L "today" focus; this gives the all-time totals real estate).
 */
// Hoisted to module scope (were defined inside their parents — recreated every
// render, which remounts the subtree and trips react-hooks/static-components).
function Stat({ label, value, color }: { label: string; value: string; color?: string }) {
  return (
    <div style={{ display: "flex", flexDirection: "column", gap: "3px" }}>
      <p style={{ fontSize: "8px", textTransform: "uppercase", letterSpacing: "0.08em", color: "var(--text-0)", lineHeight: 1 }}>
        {label}
      </p>
      <p className="font-mono font-bold tabular-nums" style={{ fontSize: "16px", color: color ?? "var(--text-4)", letterSpacing: "-0.01em", lineHeight: 1.1 }}>
        {value}
      </p>
    </div>
  );
}

function SecondaryChip({ label, value, color }: { label: string; value: string; color?: string }) {
  return (
    <div className="shrink-0" style={{ display: "flex", flexDirection: "column", justifyContent: "center", gap: "1px" }}>
      <p style={{ fontSize: "8px", textTransform: "uppercase", letterSpacing: "0.08em", color: "var(--text-0)", lineHeight: 1 }}>
        {label}
      </p>
      <p className="font-mono tabular-nums" style={{ fontSize: "11px", fontWeight: 500, color: color ?? "var(--text-2)", lineHeight: 1.2 }}>
        {value}
      </p>
    </div>
  );
}

function AggregateStatsBand({
  totalEquity, totalCash, totalStartingCapital, totalAllTimePnl, totalReturnPct, totalRoicPct, totalPositions, portfolioCount,
}: {
  totalEquity: number; totalCash: number; totalStartingCapital: number; totalAllTimePnl: number;
  totalReturnPct: number; totalRoicPct: number; totalPositions: number; portfolioCount: number;
}) {
  const deployed = Math.max(0, totalEquity - totalCash);
  const usd = (v: number) => `$${Math.round(v).toLocaleString()}`;

  return (
    <div
      className="shrink-0"
      style={{ background: "var(--surface-1)", borderBottom: "1px solid var(--border-0)", padding: "10px 16px" }}
    >
      <p style={{ fontSize: "8px", textTransform: "uppercase", letterSpacing: "0.1em", color: "var(--text-0)", marginBottom: "8px", fontWeight: 600 }}>
        All Portfolios <span style={{ color: "var(--text-1)" }}>({portfolioCount} active)</span>
      </p>
      <div style={{ display: "grid", gridTemplateColumns: "repeat(4, minmax(0, 1fr))", gap: "12px 24px", maxWidth: "700px" }}>
        <Stat label="Total Equity"     value={usd(totalEquity)} />
        <Stat label="Starting Capital" value={usd(totalStartingCapital)} />
        <Stat label="All-Time P&L"      value={fmt$(totalAllTimePnl)} color={pnlColor(totalAllTimePnl)} />
        <Stat label="Return"            value={fmtPct(totalReturnPct)} color={pnlColor(totalReturnPct)} />
        <Stat label="Return on Invested" value={fmtPct(totalRoicPct)} color={pnlColor(totalRoicPct)} />
        <Stat label="Deployed"          value={usd(deployed)} />
        <Stat label="Cash"             value={usd(totalCash)} />
        <Stat label="Positions"        value={String(totalPositions)} />
      </div>
    </div>
  );
}

function AggregateBar({
  totalEquity, totalCash, totalDayPnl, totalExtendedHoursPnl, sessionStatus,
  totalAllTimePnl, totalReturnPct, totalPositions,
  portfoliosUp, portfoliosDown, deployedPct,
  onNewPortfolio, onUpdateAll, updatingAll, updateResult, onScanAll, scanAllRunning, scanAllLabel,
  onAnalyzeAll, analyzeAllRunning, analyzeAllLabel,
}: {
  totalEquity: number; totalCash: number; totalDayPnl: number;
  totalExtendedHoursPnl?: number; sessionStatus?: string;
  totalAllTimePnl: number; totalReturnPct: number; totalPositions: number; portfolioCount: number;
  portfoliosUp: number; portfoliosDown: number; deployedPct: number;
  onNewPortfolio: () => void;
  onUpdateAll: () => void;
  updatingAll: boolean;
  updateResult: string | null;
  onScanAll: () => void;
  scanAllRunning: boolean;
  scanAllLabel: string | null;
  onAnalyzeAll: () => void;
  analyzeAllRunning: boolean;
  analyzeAllLabel: string | null;
}) {
  const rawCount = useCountUp(totalEquity, 1200, 0);
  const animatedEquity = Number(rawCount).toLocaleString();

  const dayColor = pnlColor(totalDayPnl);
  const atColor  = pnlColor(totalAllTimePnl);

  return (
    <div
      className="flex items-center gap-4 px-4 shrink-0 flex-wrap"
      style={{ background: "var(--surface-1)", borderBottom: "1px solid var(--border-0)", minHeight: "48px", height: "48px" }}
    >
      {/* Hero 1: Total Equity */}
      <div className="shrink-0" style={{ display: "flex", flexDirection: "column", justifyContent: "center", gap: "1px" }}>
        <p style={{ fontSize: "8px", textTransform: "uppercase", letterSpacing: "0.08em", color: "var(--text-0)", lineHeight: 1 }}>
          Total Equity
        </p>
        <p className="font-mono font-bold tabular-nums" style={{ fontSize: "20px", color: "var(--text-4)", letterSpacing: "-0.02em", lineHeight: 1.1 }}>
          ${animatedEquity}
        </p>
      </div>

      <div className="w-px shrink-0" style={{ height: "28px", background: "var(--border-1)" }} />

      {/* Hero 2: Day P&L — tinted inline chip */}
      <div
        className="shrink-0"
        style={{
          display: "flex", flexDirection: "column", justifyContent: "center", gap: "1px",
          padding: "3px 8px",
          borderRadius: "5px",
          background: totalDayPnl > 0
            ? "rgba(52,211,153,0.07)"
            : totalDayPnl < 0
              ? "rgba(248,113,113,0.07)"
              : "var(--surface-2)",
          border: `1px solid ${totalDayPnl > 0 ? "rgba(52,211,153,0.15)" : totalDayPnl < 0 ? "rgba(248,113,113,0.15)" : "var(--border-0)"}`,
        }}
      >
        <p style={{ fontSize: "8px", textTransform: "uppercase", letterSpacing: "0.08em", color: "var(--text-0)", lineHeight: 1 }}>Day P&L</p>
        <div style={{ display: "flex", alignItems: "baseline", gap: "5px" }}>
          <p className="font-mono tabular-nums" style={{ fontSize: "16px", fontWeight: 800, color: dayColor, letterSpacing: "-0.01em", lineHeight: 1.15 }}>
            {fmt$(totalDayPnl)}
          </p>
          {(() => {
            const ah = totalExtendedHoursPnl ?? 0;
            const showAh = (sessionStatus === "after_hours" || sessionStatus === "pre_market") && Math.abs(ah) >= 0.5;
            if (!showAh) return null;
            const ahLabel = sessionStatus === "pre_market" ? "PRE" : "AH";
            return (
              <span className="font-mono tabular-nums" style={{ fontSize: "10px", color: pnlColor(ah), opacity: 0.7 }} title={`Extended-hours (${ahLabel})`}>
                ({fmt$(ah)} {ahLabel})
              </span>
            );
          })()}
        </div>
      </div>

      <div className="w-px shrink-0" style={{ height: "28px", background: "var(--border-1)" }} />

      {/* Secondary tier — clearly smaller */}
      <SecondaryChip label="All-Time" value={`${fmt$(totalAllTimePnl)} (${fmtPct(totalReturnPct)})`} color={atColor} />

      {/* Portfolio Up/Down — renamed from "Today" */}
      <div className="shrink-0" style={{ display: "flex", flexDirection: "column", justifyContent: "center", gap: "1px" }}>
        <p style={{ fontSize: "8px", textTransform: "uppercase", letterSpacing: "0.08em", color: "var(--text-0)", lineHeight: 1 }}>Portfolios</p>
        <p className="font-mono tabular-nums" style={{ fontSize: "11px", fontWeight: 500, lineHeight: 1.2 }}>
          <span style={{ color: "var(--green)" }}>{portfoliosUp}↑</span>
          {" "}
          <span style={{ color: "var(--text-0)" }}>/</span>
          {" "}
          <span style={{ color: portfoliosDown > 0 ? "var(--red)" : "var(--text-0)" }}>{portfoliosDown}↓</span>
        </p>
      </div>

      {/* Deployed % */}
      <div className="shrink-0" style={{ display: "flex", flexDirection: "column", justifyContent: "center", gap: "1px" }}>
        <p title="Share of capital currently invested in positions (the rest is cash)" style={{ fontSize: "8px", textTransform: "uppercase", letterSpacing: "0.08em", color: "var(--text-0)", lineHeight: 1 }}>Deployed</p>
        <div style={{ display: "flex", alignItems: "center", gap: "5px" }}>
          <p className="font-mono tabular-nums" style={{ fontSize: "11px", fontWeight: 500, color: "var(--text-2)", lineHeight: 1.2 }}>
            {deployedPct.toFixed(0)}%
          </p>
          <div style={{ width: "36px", height: "3px", borderRadius: "2px", background: "var(--surface-3)", overflow: "hidden" }}>
            <div style={{
              height: "100%", borderRadius: "2px",
              width: `${Math.min(100, deployedPct)}%`,
              background: "linear-gradient(to right, var(--accent), var(--accent-bright))",
            }} />
          </div>
        </div>
      </div>

      <SecondaryChip label="Cash" value={`$${totalCash.toLocaleString(undefined, { maximumFractionDigits: 0 })}`} />
      <SecondaryChip label="Positions" value={String(totalPositions)} />

      {/* Actions — clearly separated from the data surface */}
      <div style={{
        marginLeft: "auto",
        display: "flex", gap: "8px", alignItems: "center",
        paddingLeft: "16px",
        borderLeft: "1px solid var(--border-1)",
      }}>
        <ActionBtn onClick={onUpdateAll} disabled={updatingAll} spinning={updatingAll}>
          <svg width="11" height="11" viewBox="0 0 12 12" fill="none" style={{ flexShrink: 0 }} className={updatingAll ? "animate-spin" : ""}>
            <path d="M10 6A4 4 0 1 1 6 2a4 4 0 0 1 2.83 1.17L10 2v4H6" stroke="currentColor" strokeWidth="1.4" strokeLinecap="round" strokeLinejoin="round" />
          </svg>
          {updateResult ?? "Update All"}
        </ActionBtn>
        <ActionBtn onClick={onScanAll} disabled={scanAllRunning}>
          <span style={{
            width: "6px", height: "6px", borderRadius: "50%",
            background: "currentColor", opacity: scanAllRunning ? 1 : 0.6, flexShrink: 0,
            animation: scanAllRunning ? "pulse 1s ease-in-out infinite" : "none",
          }} />
          {scanAllLabel ?? "Scan All"}
        </ActionBtn>
        <ActionBtn onClick={onAnalyzeAll} disabled={analyzeAllRunning}>
          <span style={{
            width: "6px", height: "6px", borderRadius: "50%",
            background: "currentColor", opacity: analyzeAllRunning ? 1 : 0.6, flexShrink: 0,
            animation: analyzeAllRunning ? "pulse 1s ease-in-out infinite" : "none",
          }} />
          {analyzeAllLabel ?? "Analyze All"}
        </ActionBtn>
        <ActionBtn onClick={onNewPortfolio}>
          + New
        </ActionBtn>
      </div>
    </div>
  );
}

// ---------------------------------------------------------------------------
// Analyze-All Review Queue
// ---------------------------------------------------------------------------

function ReviewQueueRow({ action }: { action: ReviewedAction }) {
  const a = action.original;
  const decisionColor =
    action.decision === "APPROVE" ? "var(--green)" :
    action.decision === "MODIFY"  ? "var(--amber)" :
                                    "var(--red)";
  const actionColor = a.action_type === "BUY" ? "var(--green)" : "var(--red)";
  return (
    <div style={{
      display: "grid",
      gridTemplateColumns: "60px 48px 80px 1fr 80px 1fr",
      gap: "10px",
      alignItems: "baseline",
      padding: "5px 10px",
      fontSize: "10px",
      borderBottom: "1px solid var(--border-0)",
      fontFamily: "var(--font-mono)",
    }}>
      <span style={{ color: decisionColor, fontWeight: 600, letterSpacing: "0.06em" }}>
        {action.decision}
      </span>
      <span style={{ color: actionColor, fontWeight: 700 }}>{a.action_type}</span>
      <span style={{ color: "var(--text-3)", fontWeight: 600 }}>{a.ticker}</span>
      <span style={{ color: "var(--text-1)", fontSize: "9px" }}>
        {a.shares.toLocaleString()} @ ${a.price.toFixed(2)} · score {a.quant_score.toFixed(0)}
      </span>
      {action.confidence != null && (
        <span style={{ color: "var(--text-0)", fontSize: "9px" }}
              title="Model self-rating; not a calibrated probability">
          {(action.confidence * 100).toFixed(0)}%
        </span>
      )}
      <span style={{
        color: "var(--text-1)",
        fontSize: "9px",
        overflow: "hidden",
        textOverflow: "ellipsis",
        whiteSpace: "nowrap",
      }} title={action.ai_reasoning}>
        {action.ai_reasoning}
      </span>
    </div>
  );
}

function ReviewQueuePanel({
  results,
  running,
  currentId,
  names,
  onExecute,
  onDismiss,
  onNavigate,
}: {
  results: Record<string, AnalysisSlots>;
  running: boolean;
  currentId: string | null;
  names: Map<string, string>;
  onExecute: (pid: string) => void;
  onDismiss: () => void;
  onNavigate: (pid: string) => void;
}) {
  const entries = Object.entries(results);
  if (entries.length === 0 && !running) return null;

  const totalApproved = entries.reduce((sum, [, slots]) => sum + (slots.full.result?.approved.length ?? 0), 0);
  const totalProposed = entries.reduce((sum, [, slots]) => sum + (slots.full.result?.summary.total_proposed ?? 0), 0);

  return (
    <div style={{
      borderBottom: "1px solid var(--border-1)",
      background: "var(--surface-0)",
      maxHeight: "50vh",
      overflow: "auto",
    }}>
      {/* Header */}
      <div style={{
        display: "flex",
        alignItems: "center",
        gap: "12px",
        padding: "10px 16px",
        borderBottom: "1px solid var(--border-0)",
        position: "sticky",
        top: 0,
        background: "var(--surface-0)",
        zIndex: 1,
      }}>
        <span style={{
          fontSize: "11px",
          fontWeight: 700,
          letterSpacing: "0.08em",
          textTransform: "uppercase",
          color: "var(--accent-bright)",
        }}>
          Review Queue
        </span>
        {running && currentId && (
          <span style={{ fontSize: "10px", color: "var(--amber)" }}>
            Analyzing {names.get(currentId) ?? currentId}…
          </span>
        )}
        {!running && totalProposed > 0 && (
          <span style={{ fontSize: "10px", color: "var(--text-1)" }}>
            {totalApproved} approved · {totalProposed} proposed across {entries.length} portfolio{entries.length === 1 ? "" : "s"}
          </span>
        )}
        <button
          onClick={onDismiss}
          style={{
            marginLeft: "auto",
            padding: "3px 10px",
            background: "transparent",
            border: "1px solid var(--border-1)",
            borderRadius: "4px",
            color: "var(--text-1)",
            fontSize: "10px",
            cursor: "pointer",
          }}
        >
          Dismiss
        </button>
      </div>

      {/* Per-portfolio sections */}
      {entries.map(([pid, slots]) => {
        const r = slots.full;
        const name = names.get(pid) ?? pid;
        const approved = r.result?.approved ?? [];
        const modified = r.result?.modified ?? [];
        const vetoed = r.result?.vetoed ?? [];
        const canExecute = r.result?.summary.can_execute ?? false;

        return (
          <div key={pid} style={{ borderBottom: "1px solid var(--border-0)" }}>
            <div style={{
              display: "flex",
              alignItems: "center",
              gap: "10px",
              padding: "7px 16px",
              background: "var(--surface-1)",
            }}>
              <button
                onClick={() => onNavigate(pid)}
                style={{
                  fontSize: "10px",
                  fontWeight: 700,
                  color: "var(--text-3)",
                  letterSpacing: "0.04em",
                  background: "transparent",
                  border: "none",
                  padding: 0,
                  cursor: "pointer",
                  textDecoration: "none",
                }}
                onMouseEnter={(e) => (e.currentTarget.style.textDecoration = "underline")}
                onMouseLeave={(e) => (e.currentTarget.style.textDecoration = "none")}
                title={`Open ${name}`}
              >
                {name} ↗
              </button>
              {r.status === "running" && (
                <span style={{ fontSize: "9px", color: "var(--amber)" }}>analyzing…</span>
              )}
              {r.status === "complete" && r.result && (
                <span style={{ fontSize: "9px", color: "var(--text-1)" }}>
                  <span style={{ color: "var(--green)" }}>{approved.length} ✓</span>
                  {modified.length > 0 && <> · <span style={{ color: "var(--amber)" }}>{modified.length} ~</span></>}
                  {vetoed.length > 0 && <> · <span style={{ color: "var(--red)" }}>{vetoed.length} ✗</span></>}
                  {approved.length === 0 && modified.length === 0 && vetoed.length === 0 && (
                    <span style={{ color: "var(--text-0)" }}>no actions</span>
                  )}
                </span>
              )}
              {r.status === "error" && (
                <span style={{ fontSize: "9px", color: "var(--red)" }}>error: {r.error}</span>
              )}
              {r.status === "executing" && (
                <span style={{ fontSize: "9px", color: "var(--amber)" }}>executing…</span>
              )}
              {r.status === "executed" && (
                <span style={{ fontSize: "9px", color: "var(--green)" }}>✓ executed</span>
              )}
              {r.status === "complete" && canExecute && approved.length > 0 && (
                <button
                  onClick={() => onExecute(pid)}
                  style={{
                    marginLeft: "auto",
                    padding: "3px 10px",
                    background: "var(--accent-dim)",
                    border: "1px solid var(--accent-border)",
                    borderRadius: "4px",
                    color: "var(--accent-bright)",
                    fontSize: "10px",
                    fontWeight: 600,
                    cursor: "pointer",
                    letterSpacing: "0.04em",
                    textTransform: "uppercase",
                  }}
                >
                  Execute ({approved.length})
                </button>
              )}
            </div>
            {r.status === "complete" && r.result && (
              <>
                {approved.map((a, i) => <ReviewQueueRow key={`a-${i}`} action={a} />)}
                {modified.map((a, i) => <ReviewQueueRow key={`m-${i}`} action={a} />)}
                {vetoed.map((a, i) => <ReviewQueueRow key={`v-${i}`} action={a} />)}
              </>
            )}
          </div>
        );
      })}
    </div>
  );
}

function ActionBtn({ onClick, disabled, spinning, children }: {
  onClick: () => void;
  disabled?: boolean;
  spinning?: boolean;
  children: React.ReactNode;
}) {
  return (
    <button
      onClick={onClick}
      disabled={disabled}
      style={{
        display: "inline-flex", alignItems: "center", gap: "5px",
        padding: "0 12px", height: "28px",
        background: "transparent",
        border: "1px solid var(--border-1)",
        borderRadius: "6px",
        color: (disabled && !spinning) ? "var(--accent)" : "var(--text-1)",
        fontSize: "11px", fontWeight: 600,
        letterSpacing: "0.06em", textTransform: "uppercase",
        cursor: disabled ? "not-allowed" : "pointer",
        transition: "border-color 0.15s, color 0.15s",
        opacity: disabled ? 0.75 : 1,
        whiteSpace: "nowrap",
      }}
      onMouseEnter={(e) => {
        if (!disabled) {
          e.currentTarget.style.borderColor = "var(--accent)";
          e.currentTarget.style.color = "var(--accent)";
        }
      }}
      onMouseLeave={(e) => {
        if (!disabled) {
          e.currentTarget.style.borderColor = "var(--border-1)";
          e.currentTarget.style.color = "var(--text-1)";
        }
      }}
    >
      {children}
    </button>
  );
}

// ---------------------------------------------------------------------------
// Sort + View controls bar
// ---------------------------------------------------------------------------

function ControlsBar({
  sortKey, onSort, viewMode, onView,
}: {
  sortKey: SortKey;
  onSort: (k: SortKey) => void;
  viewMode: ViewMode;
  onView: (v: ViewMode) => void;
}) {
  const sortOptions: { key: SortKey; label: string }[] = [
    { key: "day_pnl",          label: "Day P&L" },
    { key: "total_return_pct", label: "Return" },
    { key: "equity",           label: "Equity" },
    { key: "deployed_pct",     label: "Deployed" },
    { key: "name",             label: "Name" },
  ];
  const viewOptions: { key: ViewMode; label: string }[] = [
    { key: "grid",  label: "Grid" },
    { key: "map",   label: "Map" },
    { key: "chart", label: "Chart" },
    { key: "dna",   label: "DNA" },
  ];

  return (
    <div style={{
      display: "flex", alignItems: "center", gap: "12px",
      padding: "8px 20px",
      background: "var(--surface-0)",
      borderBottom: "1px solid var(--border-0)",
      flexShrink: 0,
    }}>
      {/* Sort controls */}
      <span style={{ fontSize: "9px", textTransform: "uppercase", letterSpacing: "0.08em", color: "var(--text-0)" }}>Sort</span>
      <div style={{ display: "flex", gap: "4px" }}>
        {sortOptions.map((opt) => (
          <button
            key={opt.key}
            onClick={() => onSort(opt.key)}
            style={{
              padding: "3px 9px",
              borderRadius: "4px",
              fontSize: "10px", fontWeight: sortKey === opt.key ? 700 : 500,
              color: sortKey === opt.key ? "var(--accent)" : "var(--text-1)",
              background: sortKey === opt.key ? "rgba(124,92,252,0.10)" : "transparent",
              border: sortKey === opt.key ? "1px solid rgba(124,92,252,0.25)" : "1px solid transparent",
              cursor: "pointer",
              transition: "all 0.15s",
            }}
          >
            {opt.label}{sortKey === opt.key && opt.key !== "name" ? " ↓" : ""}
          </button>
        ))}
      </div>

      {/* Spacer */}
      <div style={{ flex: 1 }} />

      {/* View toggle */}
      <span style={{ fontSize: "9px", textTransform: "uppercase", letterSpacing: "0.08em", color: "var(--text-0)" }}>View</span>
      <div style={{ display: "flex", gap: "2px", background: "var(--surface-2)", borderRadius: "6px", padding: "2px" }}>
        {viewOptions.map((opt) => (
          <button
            key={opt.key}
            onClick={() => onView(opt.key)}
            style={{
              padding: "3px 12px",
              borderRadius: "4px",
              fontSize: "10px", fontWeight: viewMode === opt.key ? 700 : 500,
              color: viewMode === opt.key ? "var(--text-4)" : "var(--text-1)",
              background: viewMode === opt.key ? "var(--surface-4)" : "transparent",
              border: "none",
              cursor: "pointer",
              transition: "all 0.15s",
            }}
          >
            {opt.label}
          </button>
        ))}
      </div>
    </div>
  );
}

// ---------------------------------------------------------------------------
// Portfolio card
// ---------------------------------------------------------------------------

function PortfolioCard({ summary, scanResult, topHoldings }: {
  summary: PortfolioSummary;
  totalEquity: number;
  scanResult?: ScanAllPortfolioResult;
  topHoldings: CrossPortfolioMover[];
}) {
  const [confirmDelete, setConfirmDelete] = useState(false);
  const [hovered, setHovered] = useState(false);
  const setPortfolio = usePortfolioStore((s) => s.setPortfolio);
  const queryClient = useQueryClient();

  const deleteMutation = useMutation({
    mutationFn: () => api.deletePortfolio(summary.id),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ["portfolios"] });
      queryClient.invalidateQueries({ queryKey: ["overview"] });
      setConfirmDelete(false);
      toast.success("Portfolio deleted", summary.name);
    },
  });

  const regimeColor =
    summary.regime === "BULL" ? "var(--green)"
    : summary.regime === "BEAR" ? "var(--red)"
    : "var(--amber)";

  const glow = !summary.error ? cardGlow(summary.total_return_pct ?? 0) : "none";
  const hasSparkline = (summary.sparkline?.length ?? 0) >= 2;

  const cardBg = hovered ? "var(--surface-2)" : "var(--surface-1)";
  const cardBorder = hovered ? "rgba(255,255,255,0.10)" : "var(--border-0)";

  return (
    <div
      style={{
        position: "relative",
        background: cardBg,
        border: `1px solid ${cardBorder}`,
        borderRadius: "8px",
        boxShadow: hovered ? `${glow !== "none" ? glow + ", " : ""}0 4px 16px rgba(0,0,0,0.3)` : glow,
        transition: "background 0.2s ease, border-color 0.2s ease, box-shadow 0.25s ease, transform 0.2s ease",
        transform: hovered ? "translateY(-2px)" : "translateY(0)",
        overflow: "hidden",
        display: "flex",
        flexDirection: "column",
        cursor: "pointer",
      }}
      onClick={() => setPortfolio(summary.id)}
      onMouseEnter={() => setHovered(true)}
      onMouseLeave={() => setHovered(false)}
    >
      {/* Delete */}
      <button
        onClick={(e) => {
          e.stopPropagation();
          if (confirmDelete) deleteMutation.mutate();
          else setConfirmDelete(true);
        }}
        style={{
          position: "absolute", top: "6px", right: "6px", zIndex: 10,
          fontSize: "10px", padding: "2px 5px", background: "none", border: "none",
          color: confirmDelete ? "var(--red)" : "transparent",
          fontWeight: confirmDelete ? 600 : 400, cursor: "pointer",
          transition: "color 0.15s",
        }}
        onMouseEnter={(e) => { e.stopPropagation(); if (!confirmDelete) e.currentTarget.style.color = "rgba(248,113,113,0.50)"; }}
        onMouseLeave={(e) => { e.stopPropagation(); if (!confirmDelete) e.currentTarget.style.color = "transparent"; }}
      >
        {deleteMutation.isPending ? "..." : confirmDelete ? "Confirm?" : "×"}
      </button>

      {/* Card body */}
      <div style={{ padding: "10px 10px 0" }}>
        {/* Header row */}
        <div style={{ display: "flex", alignItems: "center", gap: "5px", marginBottom: "6px", paddingRight: "14px" }}>
          <h3 style={{ flex: 1, fontSize: "12px", fontWeight: 700, color: "var(--text-4)", overflow: "hidden", textOverflow: "ellipsis", whiteSpace: "nowrap" }}>
            {summary.name}
          </h3>
          <span style={{ fontSize: "8.5px", textTransform: "uppercase", letterSpacing: "0.06em", color: "var(--text-0)" }}>
            {summary.universe}
          </span>
          {summary.status && (
            <span style={{ fontSize: "8.5px", textTransform: "uppercase", letterSpacing: "0.06em", fontWeight: 600, color: summary.status === "incubating" ? "var(--amber)" : "var(--accent)" }}>
              {summary.status}
            </span>
          )}
        </div>

        {summary.error ? (
          <div style={{ fontSize: "11px", color: "var(--red)", paddingBottom: "10px" }}>{summary.error}</div>
        ) : (
          <>
            {/* Equity + all-time return */}
            <div style={{ display: "flex", alignItems: "baseline", gap: "7px", marginBottom: "5px" }}>
              <span className="font-mono font-semibold tabular-nums" style={{ fontSize: "17px", color: "var(--text-3)" }}>
                ${summary.equity.toLocaleString(undefined, { maximumFractionDigits: 0 })}
              </span>
              <span className="font-mono font-semibold tabular-nums" style={{ fontSize: "11px", color: pnlColor(summary.total_return_pct) }}>
                {fmtPct(summary.total_return_pct)}
              </span>
              <MilestoneBadge returnPct={summary.total_return_pct ?? 0} />
            </div>

            {/* Day P&L — dominant element. Shows regular-session, with after-hours bubble */}
            {(() => {
              const regPnl = summary.regular_session_pnl ?? summary.day_pnl;
              const ahPnl = summary.extended_hours_pnl ?? 0;
              const showAh = (summary.session_status === "after_hours" || summary.session_status === "pre_market") && Math.abs(ahPnl) >= 0.5;
              const ahLabel = summary.session_status === "pre_market" ? "PRE" : "AH";
              return (
            <div style={{
              display: "flex", alignItems: "center", gap: "7px", marginBottom: "7px",
              padding: "4px 7px",
              borderRadius: "5px",
              background: regPnl > 0
                ? "rgba(52,211,153,0.06)"
                : regPnl < 0
                  ? "rgba(248,113,113,0.06)"
                  : "transparent",
            }}>
              <FlashValue value={Math.round(regPnl)} className="font-mono tabular-nums" style={{
                fontSize: "15px", fontWeight: 800, letterSpacing: "-0.01em",
                color: pnlColor(regPnl),
              }}>
                {fmt$(regPnl)}
              </FlashValue>
              <span className="font-mono tabular-nums" style={{ fontSize: "11px", fontWeight: 600, color: pnlColor(regPnl), opacity: 0.80 }}>
                {regPnl !== 0 && summary.equity > 0
                  ? fmtPct((regPnl / summary.equity) * 100)
                  : ""}
              </span>
              {showAh && (
                <span className="font-mono tabular-nums" style={{ fontSize: "10px", color: pnlColor(ahPnl), opacity: 0.7 }} title={`Extended-hours (${ahLabel})`}>
                  ({fmt$(ahPnl)} {ahLabel})
                </span>
              )}
              <span style={{ flex: 1 }} />
              <span className="font-mono tabular-nums" style={{ fontSize: "9.5px", color: pnlColor(summary.unrealized_pnl), opacity: 0.60 }}>
                <span style={{ color: "var(--text-0)", fontFamily: "var(--font-sans)", marginRight: "2px" }}>unrl.</span>
                {fmt$(summary.unrealized_pnl)}
              </span>
            </div>
              );
            })()}
          </>
        )}
      </div>

      {/* Sparkline strip */}
      {!summary.error && hasSparkline && (
        <div style={{
          borderTop: "1px solid var(--border-0)",
          background: "var(--surface-0)",
          flex: 1,
          minHeight: "28px",
          overflow: "hidden",
        }}>
          <EquitySparkline values={summary.sparkline!} returnPct={summary.total_return_pct ?? 0} id={summary.id} />
        </div>
      )}

      {/* Top holdings */}
      {!summary.error && topHoldings.length > 0 && (
        <div style={{ padding: "6px 10px 0" }}>
          <div style={{ display: "flex", flexDirection: "column", gap: "3px" }}>
            {topHoldings.map((h) => (
              <div key={h.ticker} style={{ display: "flex", alignItems: "center", gap: "5px", fontSize: "10px" }}>
                <span style={{ fontFamily: "var(--font-mono)", fontWeight: 700, color: "var(--text-3)", width: "40px", flexShrink: 0 }}>
                  {h.ticker}
                </span>
                <div style={{ flex: 1, height: "2px", background: "var(--surface-3)", borderRadius: "1px", overflow: "hidden" }}>
                  <div style={{
                    height: "100%", borderRadius: "1px",
                    width: `${Math.min(100, Math.abs(h.pnl_pct) * 2)}%`,
                    background: h.pnl_pct >= 0 ? "var(--green)" : "var(--red)",
                    opacity: 0.55,
                  }} />
                </div>
                <span className="font-mono tabular-nums" style={{ color: pnlColor(h.pnl_pct), width: "40px", textAlign: "right", flexShrink: 0 }}>
                  {fmtPct(h.pnl_pct)}
                </span>
              </div>
            ))}
          </div>
        </div>
      )}

      {/* Bottom stats */}
      {!summary.error && (
        <div
          style={{ padding: "5px 10px 7px", display: "flex", alignItems: "center", gap: "5px", fontSize: "9.5px", color: "var(--text-1)", borderTop: "1px solid var(--border-0)", marginTop: "6px" }}
        >
          <span
            className="tabular-nums"
            style={{
              color: regimeColor,
              fontWeight: 700,
              fontSize: "8px",
              letterSpacing: "0.08em",
              textTransform: "uppercase",
              padding: "1px 5px",
              borderRadius: "3px",
              background: summary.regime === "BEAR"
                ? "rgba(248,113,113,0.10)"
                : summary.regime === "BULL"
                  ? "rgba(52,211,153,0.08)"
                  : "rgba(251,191,36,0.08)",
            }}
            title={`Market regime: ${summary.regime ?? "unknown"} — sets how aggressively the strategy trades`}
          >{summary.regime ?? "—"}</span>
          <span style={{ color: "var(--border-2)" }}>·</span>
          <span className="tabular-nums" title="Open positions">{summary.num_positions}p</span>
          <span style={{ color: "var(--border-2)" }}>·</span>
          <span className="tabular-nums" title="Capital deployed (invested vs cash)">{summary.deployed_pct.toFixed(0)}%</span>
          <div style={{ flex: 1, height: "2px", borderRadius: "1px", background: "var(--surface-3)", overflow: "hidden", margin: "0 3px" }}>
            <div style={{
              height: "100%", borderRadius: "1px",
              width: `${Math.min(100, summary.deployed_pct)}%`,
              background: "linear-gradient(to right, var(--accent), var(--accent-bright))",
            }} />
          </div>
          <span style={{ color: "var(--text-0)" }}>cash</span>
          <span className="font-mono tabular-nums" style={{ color: "var(--text-2)", fontWeight: 600 }}>${summary.cash.toLocaleString(undefined, { maximumFractionDigits: 0 })}</span>
        </div>
      )}

      {/* Scan badge */}
      {scanResult && (
        <div
          style={{
            padding: "5px 14px 7px",
            borderTop: "1px solid var(--border-0)",
            display: "flex", alignItems: "center", gap: "6px",
            fontSize: "10px", color: "var(--text-1)",
          }}
        >
          <span
            style={{
              width: "6px", height: "6px", borderRadius: "50%", flexShrink: 0,
              background:
                scanResult.status === "complete" ? "var(--green)"
                : scanResult.status === "error"   ? "var(--red)"
                : "var(--amber)",
              animation: scanResult.status === "running"
                ? "pulse 1s ease-in-out infinite"
                : "none",
            }}
          />
          {scanResult.status === "running" && (
            <span style={{ color: "var(--amber)" }}>Scanning…</span>
          )}
          {scanResult.status === "complete" && (
            <span style={{ color: "var(--green)" }}>
              +{scanResult.added} added · {scanResult.active} active
            </span>
          )}
          {scanResult.status === "error" && (
            <span style={{ color: "var(--red)" }}>
              Scan error{scanResult.error ? ` — ${scanResult.error.slice(0, 40)}` : ""}
            </span>
          )}
        </div>
      )}
    </div>
  );
}

// ---------------------------------------------------------------------------
// Attention panel
// ---------------------------------------------------------------------------

function AttentionPanel({ portfolios, onNavigate }: {
  portfolios: PortfolioSummary[];
  onNavigate: (id: string) => void;
}) {
  const items = useMemo(() => {
    const result: { id: string; name: string; reason: string; severity: "error" | "warn" }[] = [];
    for (const p of portfolios) {
      if (p.error) {
        result.push({ id: p.id, name: p.name, reason: p.error.slice(0, 48), severity: "error" });
      } else if (p.num_positions === 0 && p.deployed_pct === 0) {
        result.push({ id: p.id, name: p.name, reason: "No positions", severity: "warn" });
      } else if (p.deployed_pct < 25) {
        result.push({ id: p.id, name: p.name, reason: `${p.deployed_pct.toFixed(0)}% deployed — high idle cash`, severity: "warn" });
      }
    }
    return result;
  }, [portfolios]);

  if (items.length === 0) {
    return (
      <div style={{ padding: "12px 14px" }}>
        <SideHeader>Attention</SideHeader>
        <div style={{ marginTop: "10px", fontSize: "10px", color: "var(--text-0)", fontStyle: "italic" }}>
          All portfolios nominal
        </div>
      </div>
    );
  }

  return (
    <div style={{ padding: "12px 14px" }}>
      <SideHeader>Attention ({items.length})</SideHeader>
      <div style={{ marginTop: "8px", display: "flex", flexDirection: "column", gap: "4px" }}>
        {items.map((item) => (
          <button
            key={item.id}
            onClick={() => onNavigate(item.id)}
            style={{
              display: "block", width: "100%", textAlign: "left",
              padding: "6px 8px",
              background: item.severity === "error" ? "rgba(248,113,113,0.06)" : "rgba(251,191,36,0.05)",
              border: `1px solid ${item.severity === "error" ? "rgba(248,113,113,0.18)" : "rgba(251,191,36,0.15)"}`,
              borderRadius: "5px",
              cursor: "pointer",
              transition: "background 0.15s",
            }}
            onMouseEnter={(e) => { e.currentTarget.style.background = item.severity === "error" ? "rgba(248,113,113,0.10)" : "rgba(251,191,36,0.08)"; }}
            onMouseLeave={(e) => { e.currentTarget.style.background = item.severity === "error" ? "rgba(248,113,113,0.06)" : "rgba(251,191,36,0.05)"; }}
          >
            <div style={{ fontSize: "10px", fontWeight: 700, color: item.severity === "error" ? "var(--red)" : "var(--amber)", marginBottom: "1px" }}>
              {item.name}
            </div>
            <div style={{ fontSize: "9.5px", color: "var(--text-1)" }}>{item.reason}</div>
          </button>
        ))}
      </div>
    </div>
  );
}

// ---------------------------------------------------------------------------
// Movers panel
// ---------------------------------------------------------------------------

function MoversPanel({ topMovers, bottomMovers, onNavigate }: {
  topMovers: CrossPortfolioMover[];
  bottomMovers: CrossPortfolioMover[];
  onNavigate: (id: string) => void;
}) {
  function MoverRow({ m, positive }: { m: CrossPortfolioMover; positive: boolean }) {
    const pct = m.day_change_pct ?? m.pnl_pct;
    const pnlVal = m.pnl;
    return (
      <button
        onClick={() => onNavigate(m.portfolio_id)}
        style={{
          display: "flex", alignItems: "center", gap: "6px",
          width: "100%", textAlign: "left",
          padding: "5px 6px",
          background: "transparent",
          border: "none",
          borderRadius: "4px",
          cursor: "pointer",
          transition: "background 0.15s",
        }}
        onMouseEnter={(e) => { e.currentTarget.style.background = "var(--surface-2)"; }}
        onMouseLeave={(e) => { e.currentTarget.style.background = "transparent"; }}
      >
        <span className="font-mono" style={{ fontSize: "10px", fontWeight: 700, color: "var(--text-3)", width: "36px", flexShrink: 0 }}>
          {m.ticker}
        </span>
        <span style={{ fontSize: "9px", color: "var(--text-0)", flex: 1, overflow: "hidden", textOverflow: "ellipsis", whiteSpace: "nowrap" }}>
          {m.portfolio_name}
        </span>
        <span className="font-mono tabular-nums" style={{ fontSize: "10px", fontWeight: 600, color: positive ? "var(--green)" : "var(--red)", flexShrink: 0 }}>
          {pct >= 0 ? "+" : ""}{pct.toFixed(1)}%
        </span>
        <span className="font-mono tabular-nums" style={{ fontSize: "9px", color: positive ? "var(--green)" : "var(--red)", opacity: 0.7, flexShrink: 0, marginLeft: "2px" }}>
          {pnlVal >= 0 ? "+" : ""}${Math.abs(pnlVal).toFixed(0)}
        </span>
      </button>
    );
  }

  const hasMovers = topMovers.length > 0 || bottomMovers.length > 0;

  return (
    <div style={{ padding: "12px 14px" }}>
      <SideHeader>Movers</SideHeader>
      {!hasMovers ? (
        <div style={{ marginTop: "10px", fontSize: "10px", color: "var(--text-0)", fontStyle: "italic" }}>No position data</div>
      ) : (
        <>
          {topMovers.length > 0 && (
            <div style={{ marginTop: "8px" }}>
              <div style={{ fontSize: "8.5px", textTransform: "uppercase", letterSpacing: "0.07em", color: "var(--green)", opacity: 0.7, marginBottom: "3px" }}>Top</div>
              {topMovers.slice(0, 5).map((m) => (
                <MoverRow key={`${m.ticker}:${m.portfolio_id}`} m={m} positive={true} />
              ))}
            </div>
          )}
          {bottomMovers.length > 0 && (
            <div style={{ marginTop: topMovers.length > 0 ? "10px" : "8px" }}>
              <div style={{ fontSize: "8.5px", textTransform: "uppercase", letterSpacing: "0.07em", color: "var(--red)", opacity: 0.7, marginBottom: "3px" }}>Bottom</div>
              {bottomMovers.slice(0, 5).map((m) => (
                <MoverRow key={`${m.ticker}:${m.portfolio_id}`} m={m} positive={false} />
              ))}
            </div>
          )}
        </>
      )}
    </div>
  );
}


// ---------------------------------------------------------------------------
// Main page
// ---------------------------------------------------------------------------

export default function OverviewPage() {
  const [showCreate, setShowCreate] = useState(false);
  const [updatingAll, setUpdatingAll] = useState(false);
  const [updateResult, setUpdateResult] = useState<string | null>(null);
  const [sortKey, setSortKey] = useState<SortKey>("day_pnl");
  const [viewMode, setViewMode] = useState<ViewMode>("grid");
  const queryClient = useQueryClient();
  const { data: overview, isLoading, isError, error, refetch } = useOverview();
  const { data: portfolioList } = usePortfolios();
  const setPortfolio = usePortfolioStore((s) => s.setPortfolio);

  const deleteMutation = useMutation({
    mutationFn: (id: string) => api.deletePortfolio(id),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ["portfolios"] });
      queryClient.invalidateQueries({ queryKey: ["overview"] });
    },
  });
  void deleteMutation;

  const [scanAll, setScanAll] = useState<ScanAllState>({
    running: false,
    currentId: null,
    results: {},
  });
  const scanCancelledRef = useRef(false);

  const [analyzeAll, setAnalyzeAll] = useState<AnalyzeAllState>({
    running: false,
    currentId: null,
  });
  const analyzeCancelledRef = useRef(false);
  const portfolioAnalyses = useAnalysisStore((s) => s.portfolioAnalyses);
  const setPortfolioAnalysis = useAnalysisStore((s) => s.setPortfolioAnalysis);
  const clearAllAnalyses = useAnalysisStore((s) => s.clearAllAnalyses);

  const wasScanAllRunning = useRef(false);
  useEffect(() => {
    if (wasScanAllRunning.current && !scanAll.running) play("scanComplete");
    wasScanAllRunning.current = scanAll.running;
  }, [scanAll.running]);

  const doneRef = useRef(0);
  const handleUpdateAll = async () => {
    play("update");
    const ids = (portfolioList?.portfolios ?? []).filter((p) => p.in_rotation).map((p) => p.id);
    if (ids.length === 0) return;
    setUpdatingAll(true);
    setUpdateResult(null);
    doneRef.current = 0;
    setUpdateResult(`0 / ${ids.length}`);
    const withTimeout = (p: Promise<unknown>, ms: number) =>
      Promise.race([p, new Promise<never>((_, rej) => setTimeout(() => rej(new Error("timeout")), ms))]);

    let failed = 0;
    try {
      await Promise.allSettled(
        ids.map((pid) =>
          withTimeout(api.updatePrices(pid), 30_000)
            .then(() => { doneRef.current += 1; setUpdateResult(`${doneRef.current} / ${ids.length}`); })
            .catch((e) => {
              failed += 1;
              doneRef.current += 1;
              setUpdateResult(`${doneRef.current} / ${ids.length}`);
              console.warn(`[updateAll] ${pid} failed:`, errMessage(e));
            })
        )
      );
      queryClient.invalidateQueries({ queryKey: ["overview"] });
      setUpdateResult(`${ids.length - failed}/${ids.length} updated${failed ? ` · ${failed} failed` : ""}`);
      if (failed > 0) {
        toast.warning("Prices updated with errors", `${ids.length - failed} of ${ids.length} portfolios updated · ${failed} failed`);
      } else {
        toast.success("Prices updated", `${ids.length} portfolio${ids.length === 1 ? "" : "s"}`);
      }
      setTimeout(() => setUpdateResult(null), 3000);
    } finally {
      setUpdatingAll(false);
    }
  };

  const handleScanAll = async () => {
    play("scan");
    const ids = (portfolioList?.portfolios ?? [])
      .filter((p) => p.in_rotation)
      .map((p) => p.id);
    if (ids.length === 0) return;

    scanCancelledRef.current = false;
    setScanAll({ running: true, currentId: ids[0], results: {} });

    for (const id of ids) {
      if (scanCancelledRef.current) break;

      setScanAll((prev) => ({
        ...prev,
        currentId: id,
        results: {
          ...prev.results,
          [id]: { status: "running", added: 0, active: 0, error: null },
        },
      }));

      try {
        await api.scan(id);

        const FRONTEND_TIMEOUT_MS = 9 * 60 * 1000;
        const POLL_INTERVAL_MS = 3000;
        const deadline = Date.now() + FRONTEND_TIMEOUT_MS;

        let finalStatus: ScanJobStatus = { status: "running" };
        while (Date.now() < deadline && !scanCancelledRef.current) {
          await new Promise((res) => setTimeout(res, POLL_INTERVAL_MS));
          finalStatus = await api.scanStatus(id);
          if (finalStatus.status !== "running") break;
        }

        if (finalStatus.status === "complete" && finalStatus.result) {
          setScanAll((prev) => ({
            ...prev,
            results: {
              ...prev.results,
              [id]: {
                status: "complete",
                added: finalStatus.result!.added,
                active: finalStatus.result!.total_active,
                error: null,
              },
            },
          }));
          queryClient.invalidateQueries({ queryKey: ["overview"] });
        } else {
          setScanAll((prev) => ({
            ...prev,
            results: {
              ...prev.results,
              [id]: {
                status: "error",
                added: 0,
                active: 0,
                error: finalStatus.error ?? "Scan timed out",
              },
            },
          }));
        }
      } catch (err) {
        setScanAll((prev) => ({
          ...prev,
          results: {
            ...prev.results,
            [id]: {
              status: "error",
              added: 0,
              active: 0,
              error: err instanceof Error ? err.message : "Unknown error",
            },
          },
        }));
      }
    }

    setScanAll((prev) => ({ ...prev, running: false, currentId: null }));
    setTimeout(() => {
      if (!scanCancelledRef.current) {
        setScanAll({ running: false, currentId: null, results: {} });
      }
    }, 5000);
  };

  const handleAnalyzeAll = async () => {
    const ids = (portfolioList?.portfolios ?? [])
      .filter((p) => p.in_rotation)
      .map((p) => p.id);
    if (ids.length === 0) return;

    analyzeCancelledRef.current = false;
    // Reset prior results for a clean slate, then mark first as running.
    clearAllAnalyses();
    setAnalyzeAll({ running: true, currentId: ids[0] });

    for (const id of ids) {
      if (analyzeCancelledRef.current) break;

      setAnalyzeAll((prev) => ({ ...prev, currentId: id }));
      setPortfolioAnalysis(id, "full", { status: "running", result: null, error: null });

      try {
        const result = await api.analyze(id, "full", true);
        setPortfolioAnalysis(id, "full", {
          status: "complete",
          result,
          error: null,
          analyzedAt: new Date().toLocaleTimeString(),
        });
      } catch (err) {
        setPortfolioAnalysis(id, "full", {
          status: "error",
          result: null,
          error: err instanceof Error ? err.message : "Unknown error",
        });
      }
    }

    setAnalyzeAll({ running: false, currentId: null });
  };

  const handleExecutePortfolio = async (pid: string) => {
    setPortfolioAnalysis(pid, "full", { status: "executing" });
    try {
      const execution = await api.execute(pid);
      if (execution.retryable || execution.blocked) {
        const pending = await api.analyzePending(pid);
        setPortfolioAnalysis(pid, "full", {
          status: "complete",
          result: "summary" in pending ? pending : null,
          error: execution.message ?? "Execution remains available to retry.",
        });
        return;
      }
      if (execution.executed === 0) {
        setPortfolioAnalysis(pid, "full", {
          status: "error",
          result: null,
          error: execution.message ?? "Zero trades executed.",
        });
        return;
      }
      setPortfolioAnalysis(pid, "full", { status: "executed", result: null });
      queryClient.invalidateQueries({ queryKey: ["overview"] });
    } catch (err) {
      setPortfolioAnalysis(pid, "full", {
        status: "error",
        error: err instanceof Error ? err.message : "Execute failed",
      });
    }
  };

  const dismissAnalyzeAll = () => {
    analyzeCancelledRef.current = true;
    setAnalyzeAll({ running: false, currentId: null });
    clearAllAnalyses();
  };

  useEffect(() => {
    return () => {
      scanCancelledRef.current = true;
      analyzeCancelledRef.current = true;
    };
  }, []);

  const names = useMemo(
    () => new Map((portfolioList?.portfolios ?? []).map((p) => [p.id, p.name])),
    [portfolioList?.portfolios],
  );

  // sorted MUST stay above the isLoading early return — hooks can't be called after a conditional return
  const sorted = useMemo(() => {
    const summaries = overview?.portfolios ?? [];
    const enriched = summaries.map((s) => ({ ...s, name: s.name || names.get(s.id) || s.id }));
    return [...enriched].sort((a, b) => {
      switch (sortKey) {
        case "day_pnl":          return (b.day_pnl ?? 0) - (a.day_pnl ?? 0);
        case "total_return_pct": return (b.total_return_pct ?? 0) - (a.total_return_pct ?? 0);
        case "equity":           return (b.equity ?? 0) - (a.equity ?? 0);
        case "deployed_pct":     return (b.deployed_pct ?? 0) - (a.deployed_pct ?? 0);
        case "name":             return (a.name ?? "").localeCompare(b.name ?? "");
        default:                 return 0;
      }
    });
  }, [overview?.portfolios, sortKey, names]);

  const scanAllLabel = useMemo(() => {
    if (!scanAll.running && Object.keys(scanAll.results).length > 0) {
      const results = Object.values(scanAll.results);
      const totalAdded = results.reduce((sum, r) => sum + r.added, 0);
      const completed = results.filter((result) => result.status === "complete").length;
      const failed = results.filter((result) => result.status === "error").length;
      return `+${totalAdded} added · ${completed}/${results.length} completed${failed ? ` · ${failed} failed` : ""}`;
    }
    if (scanAll.running && scanAll.currentId) {
      const name = names.get(scanAll.currentId) ?? scanAll.currentId;
      return `Scanning ${name}…`;
    }
    return null;
  }, [scanAll, names]);

  const analyzeAllLabel = useMemo(() => {
    if (analyzeAll.running && analyzeAll.currentId) {
      const name = names.get(analyzeAll.currentId) ?? analyzeAll.currentId;
      return `Analyzing ${name}…`;
    }
    return null;
  }, [analyzeAll, names]);

  const holdingsMap = useMemo(() => {
    const map = new Map<string, CrossPortfolioMover[]>();
    const all = overview?.all_positions ?? [];
    for (const pos of all) {
      const arr = map.get(pos.portfolio_id) ?? [];
      arr.push(pos);
      map.set(pos.portfolio_id, arr);
    }
    map.forEach((arr, id) => {
      map.set(id, [...arr].sort((a, b) => (b.market_value ?? 0) - (a.market_value ?? 0)).slice(0, 3));
    });
    return map;
  }, [overview?.all_positions]);

  if (isLoading) {
    return (
      <div style={{ flex: 1, display: "flex", flexDirection: "column", overflow: "hidden", background: "#040608" }}>
        {/* Skeleton aggregate bar */}
        <div style={{ background: "var(--surface-1)", borderBottom: "1px solid var(--border-0)", minHeight: "68px", display: "flex", alignItems: "center", padding: "0 20px", gap: "24px" }}>
          <SkeletonBlock width={140} height={26} />
          <SkeletonBlock width={90} height={20} />
          <SkeletonBlock width={100} height={20} />
          <SkeletonBlock width={60} height={20} />
          <SkeletonBlock width={80} height={20} />
        </div>
        {/* Skeleton controls bar */}
        <div style={{ background: "var(--surface-0)", borderBottom: "1px solid var(--border-0)", minHeight: "36px", display: "flex", alignItems: "center", padding: "0 20px", gap: "8px" }}>
          <SkeletonBlock width={32} height={12} />
          <SkeletonBlock width={220} height={22} />
        </div>
        {/* Skeleton grid */}
        <div style={{ flex: 1, overflow: "hidden", display: "flex" }}>
          <div style={{ width: "220px", flexShrink: 0, borderRight: "1px solid var(--border-0)", background: "var(--surface-0)", padding: "14px" }}>
            <SkeletonBlock width={80} height={10} style={{ marginBottom: 12 }} />
            <SkeletonBlock width="100%" height={52} style={{ marginBottom: 6 }} />
            <SkeletonBlock width="100%" height={52} style={{ marginBottom: 6 }} />
          </div>
          <div style={{ flex: 1, padding: "14px 16px", display: "grid", gridTemplateColumns: "repeat(auto-fill, minmax(290px, 1fr))", gap: "10px", alignContent: "start" }}>
            {Array.from({ length: 9 }).map((_, i) => (
              <SkeletonBlock key={i} width="100%" height={160} />
            ))}
          </div>
        </div>
      </div>
    );
  }

  if (isError || !overview) {
    return (
      <div style={{ flex: 1, display: "grid", placeItems: "center", background: "#040608", textAlign: "center" }}>
        <div>
          <div style={{ color: "var(--red)", fontWeight: 700, marginBottom: 8 }}>Portfolio overview unavailable</div>
          <div style={{ color: "var(--text-1)", fontSize: 12, marginBottom: 14 }}>
            {isError ? errMessage(error) : "The overview API returned no data."}
          </div>
          <button className="dbtn" onClick={() => void refetch()}>Retry</button>
        </div>
      </div>
    );
  }

  const summaries = overview?.portfolios ?? [];
  const enriched = summaries.map((s) => ({ ...s, name: s.name || names.get(s.id) || s.id }));
  const totalEquity = overview?.total_equity ?? 0;
  const totalCash   = overview?.total_cash ?? 0;

  // Computed aggregates — skip portfolios flagged exclude_from_aggregates.
  // Backend already excludes them from total_equity/total_day_pnl/etc.; this
  // keeps the frontend-derived counts consistent.
  const aggregable = enriched.filter((s) => !s.exclude_from_aggregates);
  const portfoliosUp   = aggregable.filter((s) => s.day_pnl > 0).length;
  const portfoliosDown = aggregable.filter((s) => s.day_pnl < 0).length;
  const deployedPct    = totalEquity > 0 ? ((totalEquity - totalCash) / totalEquity) * 100 : 0;


  return (
    <div style={{ flex: 1, display: "flex", flexDirection: "column", overflow: "hidden", background: "#040608" }}>
      {/* Aggregate stats bar */}
      <AggregateBar
        totalEquity={totalEquity}
        totalCash={totalCash}
        totalDayPnl={overview?.total_day_pnl ?? 0}
        totalExtendedHoursPnl={overview?.total_extended_hours_pnl}
        sessionStatus={overview?.session_status}
        totalAllTimePnl={overview?.total_all_time_pnl ?? 0}
        totalReturnPct={overview?.total_return_pct ?? 0}
        totalPositions={overview?.total_positions ?? 0}
        portfolioCount={aggregable.length}
        portfoliosUp={portfoliosUp}
        portfoliosDown={portfoliosDown}
        deployedPct={deployedPct}
        onNewPortfolio={() => setShowCreate(true)}
        onUpdateAll={handleUpdateAll}
        updatingAll={updatingAll}
        updateResult={updateResult}
        onScanAll={handleScanAll}
        scanAllRunning={scanAll.running}
        scanAllLabel={scanAllLabel}
        onAnalyzeAll={handleAnalyzeAll}
        analyzeAllRunning={analyzeAll.running}
        analyzeAllLabel={analyzeAllLabel}
      />

      {/* Aggregate stats across all active portfolios — under the day stats */}
      <AggregateStatsBand
        totalEquity={totalEquity}
        totalCash={totalCash}
        totalStartingCapital={overview?.total_starting_capital ?? 0}
        totalAllTimePnl={overview?.total_all_time_pnl ?? 0}
        totalReturnPct={overview?.total_return_pct ?? 0}
        totalRoicPct={overview?.total_roic_pct ?? 0}
        totalPositions={overview?.total_positions ?? 0}
        portfolioCount={aggregable.length}
      />

      {/* Analyze-All review queue — only shown when active */}
      <ReviewQueuePanel
        results={portfolioAnalyses}
        running={analyzeAll.running}
        currentId={analyzeAll.currentId}
        names={names}
        onExecute={handleExecutePortfolio}
        onDismiss={dismissAnalyzeAll}
        onNavigate={setPortfolio}
      />

      {/* Controls bar: sort + view toggle */}
      <ControlsBar
        sortKey={sortKey}
        onSort={setSortKey}
        viewMode={viewMode}
        onView={setViewMode}
      />

      {/* Body */}
      {enriched.length === 0 ? (
        <div style={{ flex: 1, display: "flex", alignItems: "center", justifyContent: "center", color: "var(--text-1)" }}>
          <div style={{ textAlign: "center" }}>
            <p style={{ fontSize: "16px", marginBottom: "10px", color: "var(--text-3)", fontWeight: 600 }}>No portfolios yet</p>
            <p style={{ fontSize: "12px", color: "var(--text-1)" }}>Create your first portfolio to get started.</p>
            <button
              onClick={() => setShowCreate(true)}
              style={{
                marginTop: "20px",
                padding: "8px 20px",
                background: "var(--accent-dim)",
                border: "1px solid var(--accent-border)",
                borderRadius: "6px",
                color: "var(--accent-bright)",
                fontSize: "11px", fontWeight: 600,
                cursor: "pointer",
                letterSpacing: "0.06em", textTransform: "uppercase",
              }}
            >
              + New Portfolio
            </button>
          </div>
        </div>
      ) : viewMode === "grid" ? (
        <div key="grid" style={{ flex: 1, overflow: "hidden", display: "flex", animation: "fadeIn 0.15s ease" }}>
          {/* Left side panel: attention + movers */}
          <div style={{
            width: "220px",
            flexShrink: 0,
            overflowY: "auto",
            borderRight: "1px solid var(--border-0)",
            background: "var(--surface-0)",
            display: "flex",
            flexDirection: "column",
          }}>
            <AttentionPanel portfolios={enriched} onNavigate={setPortfolio} />
            <div style={{ height: "1px", background: "var(--border-0)" }} />
            <MoversPanel
              topMovers={overview?.top_movers ?? []}
              bottomMovers={overview?.bottom_movers ?? []}
              onNavigate={setPortfolio}
            />
          </div>

          {/* Portfolio grid */}
          <div style={{ flex: 1, overflow: "auto", padding: "14px 16px" }}>
            <div style={{
              display: "grid",
              gridTemplateColumns: "repeat(auto-fill, minmax(290px, 1fr))",
              gap: "10px",
            }}>
              {sorted.map((s) => (
                <PortfolioCard
                  key={s.id}
                  summary={s}
                  totalEquity={totalEquity}
                  scanResult={scanAll.results[s.id]}
                  topHoldings={holdingsMap.get(s.id) ?? []}
                />
              ))}
            </div>
          </div>
        </div>
      ) : viewMode === "map" ? (
        <div key="map" style={{ flex: 1, overflow: "auto", padding: "16px 20px", animation: "fadeIn 0.15s ease" }}>
          <Suspense fallback={<LoadingPane text="Loading map…" />}>
            <ConstellationMap
              positions={overview?.all_positions ?? []}
              portfolios={enriched}
            />
          </Suspense>
        </div>
      ) : viewMode === "chart" ? (
        <div key="chart" style={{ flex: 1, overflow: "auto", padding: "16px 20px", animation: "fadeIn 0.15s ease" }}>
          <Suspense fallback={<LoadingPane text="Loading chart…" />}>
            <PerformanceChart portfolios={enriched} height={480} />
          </Suspense>
        </div>
      ) : (
        <div key="dna" style={{ flex: 1, overflow: "hidden", padding: "16px 20px", display: "flex", flexDirection: "column", animation: "fadeIn 0.15s ease" }}>
          <Suspense fallback={<LoadingPane text="Loading DNA cluster…" />}>
            <DnaClusterMap />
          </Suspense>
        </div>
      )}

      {showCreate && <HiringDesk onClose={() => setShowCreate(false)} />}
    </div>
  );
}
