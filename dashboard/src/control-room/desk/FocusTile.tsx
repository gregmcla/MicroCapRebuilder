/** Focused desk instrument — port of b-common.js tile() focus branch.
 *  Its book, its exceptions, its factor verdicts, its standing rule, its last cycle. */

import { useState } from "react";
import type { PortfolioState, PortfolioSummary, Position } from "../../lib/types";
import type { DeskStatus, DecisionTraceSummaryLite, FactorEfficacyDoc } from "../lib/types";
import { pct, sgn, usd } from "../lib/format";
import { deskCalc, isHot, mandateHint, posLabel, prettyModel, standingRule, stopDistance } from "../lib/derive";
import { DualLine, Spark } from "../lib/spark";
import { Statusline } from "../fleet/DeskTile";
import { heldDays, quoteIntegrity } from "../portfolio/position-inspector/derive";
import { to } from "../router";
import { ViewSwitcher, type CollectionView } from "../chrome/ViewSwitcher";
import { GlowCurve } from "../lib/glass";
import { glassPointer } from "../lib/glassPointer";
import type { CSSProperties } from "react";

/** Stop on the left, target on the right, a tick at the entry price and a dot
 * at today's price; the stretch from stop to price burns red when it is short
 * and the position is losing. */
function StopRange({ position, hot }: { position: Position; hot: boolean }) {
  const stop = position.effective_stop || position.stop_loss;
  const price = position.current_price;
  const entry = position.avg_cost_basis;
  if (!stop || !price) return <span className="hc-range none" />;
  const lo = Math.min(stop, price, entry);
  const hi = Math.max(position.take_profit || Math.max(price, entry) * 1.12, price, entry);
  const at = (v: number) => `${(((v - lo) / (hi - lo || 1)) * 100).toFixed(2)}%`;
  return (
    <span
      className={`hc-range${hot ? " near" : ""}`}
      title={`Stop ${usd(stop, { cents: true })} · Entry ${usd(entry, { cents: true })} · Now ${usd(price, { cents: true })}${position.take_profit ? ` · Target ${usd(position.take_profit, { cents: true })}` : ""}`}
      aria-hidden="true"
    >
      <i className="track" />
      <i
        className="fuse"
        style={{ left: at(Math.min(stop, price)), width: `calc(${at(Math.max(stop, price))} - ${at(Math.min(stop, price))})` }}
      />
      <i className="stop" style={{ left: at(stop) }} />
      {position.take_profit ? <i className="target" style={{ left: at(position.take_profit) }} /> : null}
      <i className="entry" style={{ left: at(entry) }} />
      <i className={`now ${sgn(position.unrealized_pnl)}`} style={{ left: at(price) }} />
    </span>
  );
}

function HoldingCard({
  portfolioId,
  state,
  position,
  selected,
}: {
  portfolioId: string;
  state: PortfolioState;
  position: Position;
  selected: boolean;
}) {
  const stop = stopDistance(position);
  const hot = isHot(position);
  const quote = quoteIntegrity(state, position);
  const held = heldDays(position.entry_date);
  const quoteValue = quote.state === "failed"
    ? "FAILED"
    : quote.state === "missing"
      ? "NO QUOTE"
      : quote.state === "stale"
        ? "STALE"
        : position.day_change_pct == null
          ? "UNAVAILABLE"
          : pct(position.day_change_pct, { dp: 1 });

  return (
    <a
      {...glassPointer(5)}
      className={[
        "holding-card",
        hot ? "hot" : "",
        quote.state !== "current" ? `quote-${quote.state}` : "",
        selected ? "selected" : "",
      ].filter(Boolean).join(" ")}
      href={to.position(portfolioId, position.ticker)}
      aria-label={`Inspect ${position.ticker} position`}
    >
      <header>
        <strong>{position.ticker}</strong>
        <em className={`hc-return mono ${sgn(position.unrealized_pnl)}`}>{pct(position.unrealized_pnl_pct, { dp: 1 })}</em>
        <b className="mono">{usd(position.market_value, { compact: true })}</b>
      </header>
      <div className="hc-line">
        <span className={sgn(position.unrealized_pnl)}>
          <b className="mono">{usd(position.unrealized_pnl, { sign: true, compact: true })}</b>
          <small>open</small>
        </span>
        <span
          className={quote.state === "current" && position.day_change_pct != null ? sgn(position.day_change_pct) : "quote-label"}
          title={quote.state === "current" ? undefined : quote.label}
        >
          <b className="mono">{quoteValue}</b>
          <small>today</small>
        </span>
      </div>
      <StopRange position={position} hot={hot} />
      <div className="hc-foot">
        <span className={hot ? "warning" : ""} title="Distance above the stop">
          {stop == null ? "No stop" : stop < 0 ? `${Math.abs(stop).toFixed(1)}% below stop` : `${stop.toFixed(1)}% to stop`}
        </span>
        <span title="Days held">{held == null ? "" : `${held}d`}</span>
      </div>
    </a>
  );
}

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
  const [holdingsView, setHoldingsView] = useState<CollectionView>("cards");
  const id = summary.id;
  const calc = deskCalc(state);
  const rows = [...state.positions].sort((a, b) => b.market_value - a.market_value);
  const maxPositions =
    typeof state.config?.max_positions === "number" ? (state.config.max_positions as number) : null;
  const rule = standingRule(id, state.config);
  const aiModel =
    typeof state.config?.ai_model === "string" ? (state.config.ai_model as string) : null;
  const displayDayPnl = summary.day_pnl ?? calc.dayPnl;
  const displayDayPct =
    summary.equity !== displayDayPnl
      ? (displayDayPnl / (summary.equity - displayDayPnl)) * 100
      : calc.dayPct;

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

  // Cards fill the book area: up to 4 across one row, 5-8 across two rows,
  // more than 8 at 4 across. The stylesheet drops a column when space is short.
  const cardColumns = rows.length <= 4 ? Math.max(1, rows.length) : rows.length <= 8 ? Math.ceil(rows.length / 2) : 4;
  const stopRows = rows
    .filter((p) => stopDistance(p) != null)
    .sort((a, b) => stopDistance(a)! - stopDistance(b)!)
    .slice(0, 5);

  return (
    <div className={cls} style={{ "--hue": hue } as CSSProperties} {...glassPointer()}>
      <GlowCurve
        className="focus-backdrop"
        values={calc.eqs}
        bench={calc.bench}
        hue={hue}
        id={`focus-${id}`}
      />
      <div className="thead">
        <span className="code">{code}</span>
        <span className="tname">
          <i className="hue-dot" aria-hidden="true" />
          {summary.name}
        </span>
        <span
          style={{
            fontSize: 11,
            color: "var(--ink-3)",
            marginLeft: 8,
            fontStyle: "italic",
            whiteSpace: "nowrap",
            overflow: "hidden",
            textOverflow: "ellipsis",
          }}
        >
          {mandateHint(state.config)} · {prettyModel(aiModel)}
          {totalTrades != null ? ` · ${totalTrades} trades` : ""}
        </span>
        <span className={"led " + (status?.led ?? "off")} aria-hidden="true"></span>
      </div>
      <div style={{ display: "flex", gap: 26, alignItems: "baseline", flexWrap: "wrap" }}>
        <div>
          <div className="eq">{usd(calc.equity)}</div>
          <div className={"day " + sgn(displayDayPnl)}>
            {usd(displayDayPnl, { sign: true })} · {pct(displayDayPct)} today
          </div>
        </div>
        <div style={{ display: "flex", gap: 22, flexWrap: "wrap" }}>
          <div className="readout">
            <span className="microlabel">All-time</span>
            <span className={"val " + sgn(calc.allTime)}>{pct(calc.allTime)}</span>
          </div>
          <div className="readout">
            <span className="microlabel">Open P&amp;L</span>
            <span className={"val " + sgn(calc.openPnl)}>
              {usd(calc.openPnl, { sign: true, compact: true })}
            </span>
          </div>
          <div className="readout">
            <span className="microlabel">Cash</span>
            <span className="val">
              {usd(calc.cash, { compact: true })} · {calc.equity ? ((calc.cash / calc.equity) * 100).toFixed(1) : "0.0"}%
            </span>
          </div>
          <div className="readout">
            <span className="microlabel">Positions</span>
            <span className="val">{posLabel(rows.length, maxPositions, true)}</span>
          </div>
        </div>
      </div>
      <div className="statusline" style={{ marginTop: 7 }}>
        <Statusline status={status} />
      </div>
      <div className="focusgrid">
        <div className="position-book">
          <header className="position-book-head">
            <span><b>Holdings</b><small className="mono">{rows.length} POSITIONS</small></span>
            <ViewSwitcher value={holdingsView} onChange={setHoldingsView} label="Holdings display" />
          </header>
          {holdingsView === "ledger" ? <div className="microtable">
            <table>
              <thead>
                <tr>
                  <th>Pos</th>
                  <th>Value</th>
                  <th>Day / quote</th>
                  <th>P&amp;L%</th>
                  <th>Stop</th>
                  <th>Held</th>
                </tr>
              </thead>
              <tbody>
                {rows.map((p) => {
                  const sd = stopDistance(p);
                  const hot = isHot(p);
                  const quote = quoteIntegrity(state, p);
                  const isSelected = selectedTicker?.toUpperCase() === p.ticker.toUpperCase();
                  const href = to.position(id, p.ticker);
                  const held = heldDays(p.entry_date);
                  return (
                    <tr
                      key={p.ticker}
                      role="link"
                      tabIndex={0}
                      aria-label={`Inspect ${p.ticker} position`}
                      className={[
                        hot ? "hot" : "",
                        quote.state !== "current" ? `quote-${quote.state}` : "",
                        isSelected ? "selected" : "",
                      ].filter(Boolean).join(" ")}
                      onClick={() => {
                        window.location.hash = href.slice(1);
                      }}
                      onKeyDown={(event) => {
                        if (event.key !== "Enter" && event.key !== " ") return;
                        event.preventDefault();
                        window.location.hash = href.slice(1);
                      }}
                    >
                      <td className="tk">
                        {p.ticker}
                        {hot ? " ⚠" : ""}
                        {quote.state === "stale" ? " ⧗" : ""}
                      </td>
                      <td>{usd(p.market_value, { compact: true })}</td>
                      <td
                        className={
                          quote.state === "current" && p.day_change_pct != null
                            ? sgn(p.day_change_pct)
                            : "quote-label"
                        }
                        title={quote.state === "current" ? undefined : quote.label}
                      >
                        {quote.state === "failed"
                          ? "FAILED"
                          : quote.state === "missing"
                            ? "NO QUOTE"
                            : quote.state === "stale"
                              ? "STALE"
                              : p.day_change_pct == null
                                ? "UNAVAILABLE"
                                : pct(p.day_change_pct, { dp: 1 })}
                      </td>
                      <td className={sgn(p.unrealized_pnl)}>{pct(p.unrealized_pnl_pct, { dp: 1 })}</td>
                      <td>{sd == null ? "—" : "−" + sd.toFixed(1) + "%"}</td>
                      <td>{held == null ? "—" : `${held}d`}</td>
                    </tr>
                  );
                })}
                {rows.length === 0 ? (
                  <tr>
                    <td colSpan={6} style={{ textAlign: "center", color: "var(--ink-3)", padding: 14 }}>
                      No positions — incubating; the PM researches but cannot execute
                    </td>
                  </tr>
                ) : null}
              </tbody>
            </table>
          </div> : (
            <div className="holding-card-grid" data-cols={cardColumns}>
              {rows.map((position) => (
                <HoldingCard
                  key={position.ticker}
                  portfolioId={id}
                  state={state}
                  position={position}
                  selected={selectedTicker?.toUpperCase() === position.ticker.toUpperCase()}
                />
              ))}
              {rows.length === 0 ? (
                <div className="holding-card-empty">No positions — incubating; the PM researches but cannot execute</div>
              ) : null}
            </div>
          )}
          {calc.eqs.length > 2 ? (
            <div className="eqbox">
              <span className="microlabel">
                Equity vs benchmark — {calc.sessions} sessions
              </span>
              {calc.bench.length ? (
                <DualLine a={calc.eqs} b={calc.bench} w={470} h={88} />
              ) : (
                <Spark values={calc.eqs} w={470} h={88} />
              )}
            </div>
          ) : null}
        </div>
        <div className="sidepanel">
          <div className="sideblock stoprows">
            <span className="microlabel">Closest to stop · ⚠ loser</span>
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
              <div style={{ fontSize: 11, color: "var(--ink-3)" }}>no stops armed</div>
            )}
          </div>
          <div className="sideblock">
            <span className="microlabel">PM&rsquo;s standing rule</span>
            <div className="thesisline">{rule}</div>
          </div>
          {notable.length ? (
            <details className="quiet sideblock">
              <summary>
                <span className="microlabel">
                  Factor verdicts — {efficacy?.lookback_days ?? 45}d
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
                  Last cycle · <time>{(lastCycle.started_at ?? lastCycle.timestamp)?.slice(11, 16) ?? "—"}</time>
                </span>
              </summary>
              <div style={{ marginTop: 6 }}>
                <div className="kvrow">
                  <span>Proposed → approved</span>
                  <span className="mono">
                    {lastCycle.final_summary?.total_proposed ??
                      lastCycle.proposal_ids?.length ??
                      "—"}{" "}
                    → {lastCycle.final_summary?.approved ?? lastCycle.approved ?? "—"}
                  </span>
                </div>
                <div className="kvrow">
                  <span>Vetoed by you</span>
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
            Open journal — Reading view (J)
          </a>
        </div>
      </div>
    </div>
  );
}
