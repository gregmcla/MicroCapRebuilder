/** One desk header: the numbers, the DNA, then the tabs with the desk's actions beside
 *  them. Every drawer's job now lives in a tab or the side column. */

import { useLayoutEffect, useRef } from "react";
import type { PortfolioState, PortfolioSummary } from "../../lib/types";
import { TodayFigure } from "../chrome/TodayFigure";
import { usePortfolioCommandActions } from "../commands/usePortfolioCommandActions";
import { prettyModel } from "../lib/derive";
import { pct, sgn, usd } from "../lib/format";
import { useFleetHealth } from "../lib/hooks";
import { sessionFiguresOf } from "../lib/sessionFigures";
import { to, type AnalysisMode } from "../router";
import DnaBlock from "./DnaBlock";
import { agoLabel, type DeskTab } from "./deskTabs";

export function DeskHeaderView({ summary, state }: { summary: PortfolioSummary; state: PortfolioState }) {
  const figures = sessionFiguresOf({
    session: state.session ?? summary.session,
    equity: summary.equity,
    regular: state.regular_session_pnl ?? summary.day_pnl ?? 0,
    extended: state.extended_hours_pnl ?? 0,
    status: state.session_status,
  });
  const open = state.positions.reduce((a, p) => a + p.unrealized_pnl, 0);
  const cost = state.positions.reduce((a, p) => a + p.market_value - p.unrealized_pnl, 0);
  const model = state.pm_model ?? (typeof state.config?.ai_model === "string" ? (state.config.ai_model as string) : null);
  return (
    <header className="dh">
      <div>
        <h1>{summary.name}</h1>
        <div className="sub">{prettyModel(model)}</div>
      </div>
      <div>
        <div className="dh-val">{usd(summary.equity)}</div>
        <div className="dh-lab">
          Cash <span className="mono">{usd(summary.cash, { compact: true })}</span> {summary.equity ? `${((summary.cash / summary.equity) * 100).toFixed(1)}%` : ""}
        </div>
      </div>
      <div className="figs">
        <div className="figc">
          <span className="l">All-Time</span>
          <b className={sgn(summary.total_return_pct)}>{pct(summary.total_return_pct)}</b>
          {summary.all_time_pnl != null ? <em className={sgn(summary.all_time_pnl)}>{usd(summary.all_time_pnl, { sign: true })}</em> : null}
        </div>
        <div className="figc">
          <span className="l">Open P&amp;L</span>
          <b className={sgn(open)}>{pct(cost > 0 ? (open / cost) * 100 : 0)}</b>
          <em className={sgn(open)}>{usd(open, { sign: true })}</em>
        </div>
        <TodayFigure figures={figures} size="desk" />
      </div>
      <DnaBlock config={state.config} className="dh-dna" />
    </header>
  );
}

export function DeskActionsView({
  analyzing,
  scanBusy,
  updateBusy,
  onAnalyze,
  onScan,
  onUpdate,
  updatedAgo,
  scannedAgo,
}: {
  analyzing: boolean;
  scanBusy: boolean;
  updateBusy: boolean;
  onAnalyze: (mode: AnalysisMode) => void;
  onScan: () => void;
  onUpdate: () => void;
  updatedAgo: string | null;
  scannedAgo: string | null;
}) {
  return (
    <div className="tabacts" role="group" aria-label="Desk actions">
      <button type="button" className="dh-btn primary" disabled={analyzing} onClick={() => onAnalyze("full")}>
        {analyzing ? "Analyzing…" : "Analyze"}
      </button>
      <button type="button" className="dh-tbtn" disabled={analyzing} onClick={() => onAnalyze("buys_only")}>
        Buys Only
      </button>
      <button type="button" className="dh-tbtn" disabled={analyzing} onClick={() => onAnalyze("sells_only")}>
        Sells Only
      </button>
      <button type="button" className="dh-tbtn" disabled={updateBusy} onClick={onUpdate}>
        {updateBusy ? "Updating…" : "Update"}
        {updatedAgo ? <small>{updatedAgo}</small> : null}
      </button>
      <button type="button" className="dh-tbtn" disabled={scanBusy} onClick={onScan}>
        {scanBusy ? "Scanning…" : "Scan"}
        {scannedAgo ? <small>{scannedAgo}</small> : null}
      </button>
    </div>
  );
}

function DeskActions({ pid, name, state }: { pid: string; name: string; state: PortfolioState | undefined }) {
  const { analyzing, scanning, scanMutation, updateMutation, launchAnalysis } = usePortfolioCommandActions(pid, name);
  const { data: health } = useFleetHealth();
  const scanAt = health?.desks.find((d) => d.portfolio_id === pid)?.finished_at;
  return (
    <DeskActionsView
      analyzing={analyzing}
      scanBusy={scanning || scanMutation.isPending}
      updateBusy={updateMutation.isPending}
      onAnalyze={launchAnalysis}
      onScan={() => scanMutation.mutate()}
      onUpdate={() => updateMutation.mutate()}
      updatedAgo={agoLabel(state?.timestamp)}
      scannedAgo={agoLabel(scanAt)}
    />
  );
}

const TABS: [DeskTab, string][] = [
  ["holdings", "Holdings"],
  ["watchlist", "Watchlist"],
  ["history", "History"],
  ["journal", "Journal"],
  ["intelligence", "Intelligence"],
  ["settings", "Settings"],
];

const hrefOf = (pid: string, tab: DeskTab) =>
  tab === "holdings"
    ? to.desk(pid)
    : tab === "watchlist"
      ? to.workspace(pid, "watchlist")
      : tab === "history"
        ? to.workspace(pid, "history")
        : tab === "journal"
          ? to.journal(pid)
          : tab === "intelligence"
            ? to.intelligence(pid)
            : to.settings(pid);

export function DeskTabs({ pid, name, tab, state }: { pid: string; name: string; tab: DeskTab; state: PortfolioState | undefined }) {
  const row = useRef<HTMLElement>(null);
  const line = useRef<HTMLElement>(null);
  const was = useRef<{ x: number; w: number } | null>(null);
  // The underline slides from the old tab to the new one.
  useLayoutEffect(() => {
    const on = row.current?.querySelector<HTMLElement>(".dh-tab.on");
    const bar = line.current;
    if (!on || !bar) return;
    const next = { x: on.offsetLeft + 8, w: on.offsetWidth - 16 };
    bar.style.transform = `translateX(${next.x}px)`;
    bar.style.width = `${next.w}px`;
    const from = was.current;
    was.current = next;
    if (!from || from.x === next.x || window.matchMedia?.("(prefers-reduced-motion: reduce)").matches) return;
    bar.animate?.(
      [
        { transform: `translateX(${from.x}px)`, width: `${from.w}px` },
        { transform: `translateX(${next.x}px)`, width: `${next.w}px` },
      ],
      { duration: 220, easing: "cubic-bezier(.2,.7,.2,1)" },
    );
  }, [tab]);
  return (
    <nav className="dh-tabs" ref={row} aria-label="Desk sections">
      {TABS.map(([key, label]) => (
        <a key={key} className={`dh-tab${tab === key ? " on" : ""}`} href={hrefOf(pid, key)} aria-current={tab === key ? "page" : undefined}>
          {label}
        </a>
      ))}
      <i className="dh-tabline" ref={line} aria-hidden="true" />
      <DeskActions pid={pid} name={name} state={state} />
    </nav>
  );
}
