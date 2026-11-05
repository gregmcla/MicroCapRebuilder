/** Focused desk instrument — port of b-common.js tile() focus branch.
 *  Its book, its exceptions, its factor verdicts, its DNA, its last cycle. */

import type { PortfolioState, PortfolioSummary } from "../../lib/types";
import type { DeskStatus, DecisionTraceSummaryLite, FactorEfficacyDoc } from "../lib/types";
import { pct, sgn, usd } from "../lib/format";
import { sessionFiguresOf } from "../lib/sessionFigures";
import { TodayFigure } from "../chrome/TodayFigure";
import { deskCalc, prettyModel, stopDistance } from "../lib/derive";
import { Statusline } from "../fleet/DeskTile";
import { to } from "../router";
import Ledger from "./Ledger";
import DeskChart from "./DeskChart";
import DnaBlock from "./DnaBlock";
import DeskActions from "./DeskActions";
import { glassPointer } from "../lib/glassPointer";
import type { CSSProperties } from "react";

export default function FocusTile({
  summary,
  state,
  status,
  code,
  efficacy,
  lastCycle,
  totalTrades,
  selectedTicker,
  hue,
}: {
  summary: PortfolioSummary;
  state: PortfolioState;
  status: DeskStatus | undefined;
  code: string;
  hue: string;
  efficacy: FactorEfficacyDoc | undefined;
  lastCycle: DecisionTraceSummaryLite | undefined;
  totalTrades: number | null;
  selectedTicker?: string | null;
}) {
  const id = summary.id;
  const calc = deskCalc(state);
  const rows = [...state.positions].sort((a, b) => b.market_value - a.market_value);
  const aiModel =
    state.pm_model ?? (typeof state.config?.ai_model === "string" ? (state.config.ai_model as string) : null);
  const displayDayPnl = summary.day_pnl ?? calc.dayPnl;
  const figures = sessionFiguresOf({
    session: state.session ?? summary.session,
    equity: summary.equity,
    regular: state.regular_session_pnl ?? displayDayPnl,
    extended: state.extended_hours_pnl ?? 0,
    status: state.session_status,
  });
  const openCost = state.positions.reduce((sum, p) => sum + p.market_value - p.unrealized_pnl, 0);
  const openPct = openCost > 0 ? (calc.openPnl / openCost) * 100 : 0;

  const lampOrder = efficacy?.factors
    ? Object.entries(efficacy.factors)
        .filter(([, v]) => v.verdict && v.verdict !== "UNKNOWN")
        .sort((a, b) =>
          a[1].verdict === "INVERTED" ? -1 : b[1].verdict === "INVERTED" ? 1 : (b[1].ic_mean || 0) - (a[1].ic_mean || 0),
        )
    : [];
  const notable = lampOrder.filter(([, v]) => v.verdict !== "NEUTRAL").slice(0, 3);
  const neutralCount = lampOrder.length - notable.length;

  const cls = [
    "tile",
    calc.trend30 > 0.4 ? "up" : calc.trend30 < -0.4 ? "down" : "",
    status?.led === "warn" ? "attn" : "",
    summary.status === "incubating" ? "incub" : "",
    "focus",
    "glass-focus",
  ]
    .filter(Boolean)
    .join(" ");

  const stopRows = rows
    .filter((p) => stopDistance(p) != null)
    .sort((a, b) => stopDistance(a)! - stopDistance(b)!)
    .slice(0, 5);

  return (
    <div className={cls} style={{ "--hue": hue } as CSSProperties} {...glassPointer()}>
      <div className="thead">
        <span className="code">{code}</span>
        <span className="tname">
          {summary.name}
        </span>
        <span className="focus-mandate">
          {prettyModel(aiModel)}
          {totalTrades != null ? ` · ${totalTrades} trades` : ""}
        </span>
      </div>
      <div className="focus-figures">
        <div className="focus-equity">
          <div className="eq">{usd(calc.equity)}</div>
        </div>
        <div className="figs">
          <div className="figc">
            <span className="l">All-Time</span>
            <b className={sgn(calc.allTime)}>{pct(calc.allTime)}</b>
            {summary.all_time_pnl != null && <em className={sgn(summary.all_time_pnl)}>{usd(summary.all_time_pnl, { sign: true })}</em>}
          </div>
          <div className="figc">
            <span className="l">Open P&amp;L</span>
            <b className={sgn(calc.openPnl)}>{pct(openPct)}</b>
            <em className={sgn(calc.openPnl)}>{usd(calc.openPnl, { sign: true })}</em>
          </div>
          <TodayFigure figures={figures} size="desk" />
        </div>
        <DnaBlock config={state.config} className="focus-dna" />
        <DeskChart pid={id} hue={hue} priorClose={summary.equity - displayDayPnl} />
      </div>
      <div className="statusline" style={{ marginTop: 7 }}>
        <Statusline status={status} />
      </div>
      <div className="focusgrid">
        <div className="position-book">
          <header className="position-book-head">
            <span>
              <b>Holdings</b>
              <small>{rows.length} position{rows.length === 1 ? "" : "s"}</small>
              <span className="book-cash">
                Cash <b>{usd(calc.cash, { compact: true })}</b>
                <small>{calc.equity ? ((calc.cash / calc.equity) * 100).toFixed(1) : "0.0"}%</small>
              </span>
            </span>
            <DeskActions pid={id} name={summary.name} />
          </header>
          <Ledger pid={id} state={state} figures={figures} selectedTicker={selectedTicker} />
        </div>
        <div className="sidepanel">
          <div className="sideblock stoprows">
            <span className="microlabel">Closest to Stop · ⚠ Loser</span>
            {stopRows.length ? (
              stopRows.map((p) => {
                const sd = stopDistance(p)!;
                const danger = sd < 6.5 && p.unrealized_pnl < 0;
                return (
                  <a
                    key={p.ticker}
                    href={to.position(id, p.ticker)}
                    className={"sr" + (danger ? " danger" : "")}
                    aria-label={`Inspect ${p.ticker}, ${sd.toFixed(1)} percent from stop`}
                  >
                    <span className="tk">
                      {p.ticker}
                      {danger ? " ⚠" : ""}
                    </span>
                    <span className="bar">
                      <span style={{ width: Math.min(100, (sd / 10) * 100).toFixed(0) + "%" }}></span>
                    </span>
                    <span className="dv">−{sd.toFixed(1)}%</span>
                  </a>
                );
              })
            ) : (
              <div style={{ fontSize: 13, color: "var(--ink-3)" }}>No stops armed</div>
            )}
          </div>
          {notable.length ? (
            <details className="quiet sideblock">
              <summary>
                <span className="microlabel">
                  Factor Verdicts, {efficacy?.lookback_days ?? 45}d
                </span>
              </summary>
              <div className="factorlamps" style={{ marginTop: 7 }}>
                {notable.map(([k, v]) => (
                  <div key={k} className="fl">
                    <span
                      className={"led " + (v.verdict === "INVERTED" ? "fault" : "ok")}
                      aria-hidden="true"
                    ></span>
                    {k.toUpperCase()} · {v.verdict}
                    <span className="mono">
                      IC {(v.ic_mean ?? 0) > 0 ? "+" : ""}
                      {(v.ic_mean ?? 0).toFixed(3)}
                    </span>
                  </div>
                ))}
                {neutralCount ? (
                  <div className="fl">
                    <span className="led off" aria-hidden="true"></span>
                    {neutralCount} others · NEUTRAL<span className="mono"></span>
                  </div>
                ) : null}
              </div>
            </details>
          ) : null}
          {lastCycle ? (
            <details className="quiet sideblock">
              <summary>
                <span className="microlabel">
                  Last Cycle · <time>{(lastCycle.started_at ?? lastCycle.timestamp)?.slice(11, 16) ?? "—"}</time>
                </span>
              </summary>
              <div style={{ marginTop: 6 }}>
                <div className="kvrow">
                  <span>Proposed → Approved</span>
                  <span className="mono">
                    {lastCycle.final_summary?.total_proposed ??
                      lastCycle.proposal_ids?.length ??
                      "—"}{" "}
                    → {lastCycle.final_summary?.approved ?? lastCycle.approved ?? "—"}
                  </span>
                </div>
                <div className="kvrow">
                  <span>Vetoed by You</span>
                  <span className="mono">
                    {lastCycle.final_summary?.vetoed ?? lastCycle.vetoed ?? 0}
                  </span>
                </div>
                <div className="kvrow">
                  <span>Trace</span>
                  <span className="mono" style={{ fontSize: 10 }}>
                    {lastCycle.trace_id?.slice(-13)}
                  </span>
                </div>
              </div>
            </details>
          ) : null}
          <a className="journalbtn" href={to.journal(id)}>
            Open Journal (J)
          </a>
        </div>
      </div>
    </div>
  );
}
