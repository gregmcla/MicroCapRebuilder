// Position and candidate pages: the orb stays with the PM on the left, the facts scroll on the right.
// Same sources as Classic's inspectors; every section says when its source is missing.
import { useMemo, useRef, useState, type ReactNode } from "react";
import type { ChartData, TickerInfo, TradeRationale } from "../../lib/types";
import { pct, usd } from "../lib/format";
import { useCandidateQuote, useDeskState, useLineage, useLineageSummary, usePortfolioRisk, usePortfolioWarnings, usePositionChart, usePositionRationale, useTickerDecisions, useTickerInfo, useWatchlist } from "../lib/hooks";
import { labelize, lineageEventSummary, lineageStatusLabel } from "../intelligence/derive";
import { marketTimeMilliseconds, operativeStop, positionAllocation, quoteIntegrity, tickerTransactions, transactionContext } from "../portfolio/position-inspector/derive";
import { displayScore } from "../portfolio/watchlist/derive";
import { to } from "../router";
import { ScoreBar, SourceError } from "./sections/common";
import { dateTime, shortDate, titleWords } from "./sections/text";

const RANGES = ["1D", "5D", "1M", "3M", "YTD", "ALL"];
const money = (n: number) => usd(n, { cents: true });

function bigNumber(v: number | null | undefined): string | null {
  if (v == null || !Number.isFinite(v)) return null;
  if (Math.abs(v) >= 1e12) return `$${(v / 1e12).toFixed(2)}T`;
  if (Math.abs(v) >= 1e9) return `$${(v / 1e9).toFixed(2)}B`;
  if (Math.abs(v) >= 1e6) return `$${(v / 1e6).toFixed(1)}M`;
  return usd(v);
}

function Row({ k, v, tone }: { k: string; v: ReactNode; tone?: string }) {
  if (v == null || v === "") return null;
  return (
    <div className="lm-ro">
      <span>{k}</span>
      <b className={tone}>{v}</b>
    </div>
  );
}

function Fact({ value, label, tone }: { value: ReactNode; label: string; tone?: string }) {
  return (
    <div>
      <b className={tone}>{value}</b>
      <span>{label}</span>
    </div>
  );
}

function PriceChart({ chart, entry, stop, target }: { chart: ChartData; entry?: number | null; stop?: number | null; target?: number | null }) {
  const box = useRef<HTMLDivElement>(null);
  const [hover, setHover] = useState<{ i: number; u: number } | null>(null);
  const pts = chart.data;
  const W = 1000;
  const H = 320;
  const R = 74;
  const lines = [
    { k: "Entry", v: entry, c: "#b4bac4" },
    { k: "Stop", v: stop, c: "#ff9a92" },
    { k: "Target", v: target, c: "#7fe3b4" },
  ].filter((l): l is { k: string; v: number; c: string } => typeof l.v === "number" && l.v > 0);
  const closes = pts.map((p) => p.close);
  const sma20 = chart.indicators?.sma_20 ?? [];
  const sma50 = chart.indicators?.sma_50 ?? [];
  const all = [...closes, ...lines.map((l) => l.v)];
  const lo = Math.min(...all);
  const hi = Math.max(...all);
  const pad = (hi - lo || 1) * 0.06;
  const X = (i: number) => (i / (pts.length - 1)) * (W - R);
  const Y = (v: number) => H - 14 - ((v - (lo - pad)) / (hi + 2 * pad - lo)) * (H - 28);
  const path = (vals: (number | null)[]) => {
    let on = false;
    return vals
      .map((v, i) => {
        if (v == null || !Number.isFinite(v)) {
          on = false;
          return "";
        }
        const c = on ? "L" : "M";
        on = true;
        return `${c}${X(i).toFixed(1)} ${Y(v).toFixed(1)}`;
      })
      .join(" ");
  };
  const when = (t: number) => {
    const ms = marketTimeMilliseconds(t);
    return ms == null ? "" : chart.range === "1D" || chart.range === "5D" ? dateTime(new Date(ms).toISOString()) : shortDate(new Date(ms).toISOString());
  };
  const up = closes[closes.length - 1] >= closes[0];
  const shown = hover ? pts[hover.i] : null;
  return (
    <div
      ref={box}
      className="lm-rc"
      onPointerMove={(e) => {
        const r = box.current!.getBoundingClientRect();
        const u = Math.max(0, Math.min(1, (e.clientX - r.left) / (r.width * (1 - R / W))));
        setHover({ u, i: Math.round(u * (pts.length - 1)) });
      }}
      onPointerLeave={() => setHover(null)}
    >
      <svg viewBox={`0 0 ${W} ${H}`} style={{ height: 320 }} preserveAspectRatio="none" role="img" aria-label={`${chart.ticker} price`}>
        {sma20.length === pts.length ? <path d={path(sma20)} fill="none" stroke="rgba(255,255,255,.2)" strokeWidth="1" vectorEffect="non-scaling-stroke" /> : null}
        {sma50.length === pts.length ? <path d={path(sma50)} fill="none" stroke="rgba(143,180,255,.28)" strokeWidth="1" vectorEffect="non-scaling-stroke" /> : null}
        {lines.map((l) => (
          <line key={l.k} x1="0" x2={W - R} y1={Y(l.v)} y2={Y(l.v)} stroke={l.c} strokeOpacity=".55" strokeDasharray="5 5" vectorEffect="non-scaling-stroke" />
        ))}
        <path d={path(closes)} fill="none" stroke={up ? "#7fe3b4" : "#ff9a92"} strokeWidth="1.8" vectorEffect="non-scaling-stroke" />
      </svg>
      {lines.map((l) => (
        <span key={l.k} className="lm-chl" style={{ top: `${(Y(l.v) / H) * 320}px`, color: l.c }}>
          {l.k} {l.v.toFixed(2)}
        </span>
      ))}
      {hover ? <i className="lm-rcx" style={{ left: `${(hover.i / (pts.length - 1)) * (1 - R / W) * 100}%`, opacity: 1, bottom: 0 }} /> : null}
      {shown && hover ? (
        <div className="lm-rct" style={{ left: `${Math.max(12, Math.min(80, hover.u * 92))}%`, opacity: 1 }}>
          <b>{when(shown.time)}</b> {money(shown.close)}
        </div>
      ) : null}
      <div className="lm-cvl" style={{ paddingRight: `${(R / W) * 100}%` }}>
        <span>{when(pts[0].time)}</span>
        <span>{when(pts[pts.length - 1].time)}</span>
      </div>
    </div>
  );
}

function Chart({ ticker, entry, stop, target }: { ticker: string; entry?: number | null; stop?: number | null; target?: number | null }) {
  const [range, setRange] = useState("1M");
  const chart = usePositionChart(ticker, range);
  return (
    <>
      <div className="lm-seg" style={{ margin: "14px 0 8px" }}>
        {RANGES.map((r) => (
          <button key={r} type="button" aria-current={range === r} onClick={() => setRange(r)}>
            {r === "ALL" ? "All" : r}
          </button>
        ))}
      </div>
      {chart.isError ? (
        <SourceError title="Price Chart Unavailable" error={chart.error} onRetry={() => chart.refetch()} />
      ) : chart.isLoading ? (
        <p className="lm-empty" style={{ height: 320 }}>Reading the price chart…</p>
      ) : chart.data && chart.data.data.length >= 2 ? (
        <PriceChart chart={chart.data} entry={entry} stop={stop} target={target} />
      ) : (
        <p className="lm-empty">No prices came back for this range.</p>
      )}
    </>
  );
}

function Company({ q, title, ticker }: { q: ReturnType<typeof useTickerInfo>; title: string; ticker: string }) {
  const i: TickerInfo | undefined = q.data;
  return (
    <section className="lm-isec">
      <h3>{title}</h3>
      {q.isError ? (
        <SourceError title="Company Information Unavailable" error={q.error} onRetry={() => q.refetch()} />
      ) : q.isLoading ? (
        <p className="lm-empty">Reading company information…</p>
      ) : !i ? (
        <p className="lm-empty">No company profile came back for {ticker}.</p>
      ) : (
        <>
          {i.name ? <p><b>{i.name}</b></p> : null}
          {i.description ? <p>{i.description}</p> : null}
          <div className="lm-cols">
            <Row k="Sector" v={i.sector} />
            <Row k="Industry" v={i.industry} />
            <Row k="Market Cap" v={bigNumber(i.market_cap)} />
            <Row k="Employees" v={i.employees ? i.employees.toLocaleString("en-US") : null} />
            <Row k="Trailing P/E" v={i.trailing_pe ? i.trailing_pe.toFixed(1) : null} />
            <Row k="Forward P/E" v={i.forward_pe ? i.forward_pe.toFixed(1) : null} />
            <Row k="52-Week High" v={i.week_52_high ? money(i.week_52_high) : null} />
            <Row k="52-Week Low" v={i.week_52_low ? money(i.week_52_low) : null} />
            <Row k="Analyst Target" v={i.analyst_target ? money(i.analyst_target) : null} />
            <Row k="Analyst Rating" v={i.analyst_rating ? titleWords(i.analyst_rating) : null} />
            <Row k="Beta" v={i.beta != null ? i.beta.toFixed(2) : null} />
            {i.website && /^https?:\/\//.test(i.website) ? (
              <Row k="Website" v={<a href={i.website} target="_blank" rel="noopener noreferrer">{i.website.replace(/^https?:\/\/(www\.)?/, "")}</a>} />
            ) : null}
          </div>
        </>
      )}
    </section>
  );
}

const isRationale = (v: unknown): v is TradeRationale => !!v && typeof v === "object" && typeof (v as TradeRationale).ai_reasoning === "string";

function Holding({ pid, ticker }: { pid: string; ticker: string }) {
  const stateQ = useDeskState(pid);
  const state = stateQ.data;
  const info = useTickerInfo(pid, ticker);
  const rationaleQ = usePositionRationale(pid, ticker);
  const decisions = useTickerDecisions(pid, ticker);
  const lineage = useLineageSummary(pid, ticker);
  const events = useLineage(pid, ticker);
  const risk = usePortfolioRisk(pid);
  const warningsQ = usePortfolioWarnings(pid);
  const position = state?.positions.find((p) => p.ticker.toUpperCase() === ticker) ?? null;
  const tx = useMemo(() => tickerTransactions(state?.transactions ?? [], ticker), [state?.transactions, ticker]);
  if (stateQ.isError) return <SourceError title="Desk Book Unavailable" error={stateQ.error} onRetry={() => stateQ.refetch()} />;
  if (!state || !position) return <p className="lm-empty">{state ? `${ticker} isn’t in the current book.` : "Reading the book…"}</p>;
  const fromState = state.position_rationales?.[ticker];
  const r = isRationale(fromState) ? fromState : isRationale(rationaleQ.data) ? rationaleQ.data : null;
  const stop = operativeStop(position);
  const quote = quoteIntegrity(state, position);
  const alloc = positionAllocation(position, state);
  const stopPrice = stop?.price ?? null;
  const dist = stop?.distancePct ?? null; // % of the price down to the stop, as in the Book
  const toTarget = position.take_profit > 0 ? (position.take_profit / position.current_price - 1) * 100 : null;
  const loss = stopPrice ? Math.max(0, (position.current_price - stopPrice) * position.shares) : null;
  const warnings = (warningsQ.data ?? []).filter((w) => `${w.title} ${w.description}`.toUpperCase().includes(ticker));
  return (
    <>
      <div className="lm-ifacts">
        {position.day_change != null ? <Fact value={usd(position.day_change, { sign: true })} label={`Today${position.day_change_pct != null ? `, ${pct(position.day_change_pct)}` : ""}`} tone={position.day_change >= 0 ? "pos" : "neg"} /> : null}
        <Fact value={usd(position.unrealized_pnl, { sign: true })} label={`Open P&L, ${pct(position.unrealized_pnl_pct)}`} tone={position.unrealized_pnl >= 0 ? "pos" : "neg"} />
        <Fact value={usd(position.market_value)} label={`${position.shares.toLocaleString("en-US")} Shares`} />
        <Fact value={money(position.avg_cost_basis)} label="Entry" />
        <Fact value={position.current_price > 0 ? money(position.current_price) : "Unavailable"} label="Price" />
        <Fact value={stopPrice ? money(stopPrice) : "Not Armed"} label={dist == null ? "Stop" : dist < 0 ? `Stop, Price Is ${Math.abs(dist).toFixed(1)}% Below` : `Stop, ${dist.toFixed(1)}% Away`} />
        <Fact value={position.take_profit > 0 ? money(position.take_profit) : "Not Set"} label="Target" />
      </div>
      {quote.state !== "current" ? <p className="lm-warn"><b>{quote.label}</b> Risk distances may not reflect a live quote. Book read {dateTime(state.timestamp)}.</p> : null}
      <Chart ticker={ticker} entry={position.avg_cost_basis} stop={stopPrice} target={position.take_profit} />
      <section className="lm-isec">
        <h3>Risk</h3>
        <div className="lm-cols">
          <Row k="Distance To Stop" v={dist == null ? null : dist < 0 ? `${Math.abs(dist).toFixed(1)}% Below` : `${dist.toFixed(1)}%`} tone={dist != null && dist < 3 ? "amb" : undefined} />
          <Row k="Distance To Target" v={toTarget == null ? null : `${toTarget.toFixed(1)}%`} />
          <Row k="Drop To Stop" v={loss == null ? null : dist != null && dist <= 0 ? "Already Past Its Stop" : usd(loss)} />
          <Row k="Share Of Desk" v={alloc.equityPct == null ? null : `${alloc.equityPct.toFixed(1)}%`} />
          <Row k="Share Of Invested" v={alloc.investedPct == null ? null : `${alloc.investedPct.toFixed(1)}%`} />
          <Row k="Stop Type" v={stop?.type ? titleWords(stop.type) : null} />
          <Row k="Reward To Risk" v={stopPrice && position.take_profit > 0 && position.current_price > stopPrice ? `${((position.take_profit - position.current_price) / (position.current_price - stopPrice)).toFixed(1)} To 1` : null} />
          <Row k="Held Since" v={shortDate(position.entry_date)} />
        </div>
        {warnings.map((w) => <p key={w.id} className="lm-warn" style={{ marginTop: 8 }}><b>{w.title}</b> {w.description}</p>)}
        {dist != null && dist < 3 && stopPrice ? (
          <p className="lm-warn" style={{ marginTop: 8 }}>
            <b>{dist < 0 ? "Below Its Stop" : "Near Its Stop"}</b> {Math.abs(dist).toFixed(1)}% {dist < 0 ? "below" : "above"} the stop at {money(stopPrice)}.
          </p>
        ) : null}
        {risk.isError ? <SourceError title="Desk Risk Unavailable" error={risk.error} onRetry={() => risk.refetch()} /> : null}
        {warningsQ.isError ? <SourceError title="Risk Warnings Unavailable" error={warningsQ.error} onRetry={() => warningsQ.refetch()} /> : null}
      </section>
      <section className="lm-isec">
        <h3>PM Decision</h3>
        {r ? (
          <>
            <p>{r.ai_reasoning}</p>
            <div className="lm-cols">
              <Row k="Decision" v={titleWords(r.ai_decision)} />
              <Row k="Confidence" v={r.ai_confidence == null ? "Not Recorded" : pct(r.ai_confidence * 100, { sign: false })} />
              <Row k="Regime At Entry" v={r.regime ? titleWords(r.regime) : null} />
              <Row k="Quant Record" v={r.quant_reason} />
            </div>
            {r.top_factors?.length ? <p className="lm-lead" style={{ marginTop: 8 }}>Top Factors At Entry: {r.top_factors.map((f) => `${titleWords(f.name)} ${Math.round(f.score)}`).join(", ")}</p> : null}
          </>
        ) : rationaleQ.isLoading ? (
          <p className="lm-empty">Reading the PM’s reasoning…</p>
        ) : rationaleQ.isError ? (
          <SourceError title="PM Reasoning Unavailable" error={rationaleQ.error} onRetry={() => rationaleQ.refetch()} />
        ) : (
          <p className="lm-empty">No PM reasoning was recorded for this position.</p>
        )}
      </section>
      {r?.mandate_fit ? (
        <section className="lm-isec">
          <h3>Mandate Fit</h3>
          {r.mandate_fit.dna_quote ? <p className="lm-quote">“{r.mandate_fit.dna_quote}”</p> : null}
          <p>{r.mandate_fit.reasoning}</p>
        </section>
      ) : null}
      <Company q={info} title="Company" ticker={ticker} />
      <section className="lm-isec">
        <h3>Decision Traces</h3>
        {decisions.isError ? (
          <SourceError title="Decision Traces Unavailable" error={decisions.error} onRetry={() => decisions.refetch()} />
        ) : decisions.data?.traces.length ? (
          decisions.data.traces.slice(0, 8).map((t) => (
            <a key={t.trace_id} className="lm-ro lm-rowlink" href={to.intelligence(pid, "record", { trace: t.trace_id })}>
              <span>{dateTime(t.timestamp)}</span>
              <b>{titleWords(t.mode)}</b>
            </a>
          ))
        ) : (
          <p className="lm-empty">{decisions.isLoading ? "Reading decision traces…" : "No traces mention this ticker."}</p>
        )}
      </section>
      <section className="lm-isec">
        <h3>Lineage</h3>
        {lineage.isError ? (
          <SourceError title="Lineage Unavailable" error={lineage.error} onRetry={() => lineage.refetch()} />
        ) : lineage.data ? (
          <div className="lm-cols">
            <Row k="First Seen" v={shortDate(lineage.data.first_seen)} />
            <Row k="First Bought" v={shortDate(lineage.data.first_bought)} />
            <Row k="Last Traded" v={shortDate(lineage.data.last_traded)} />
            <Row k="Completed Trades" v={String(lineage.data.total_trades)} />
            <Row k="Realized P&L" v={usd(lineage.data.total_pnl, { sign: true })} tone={lineage.data.total_pnl > 0 ? "pos" : lineage.data.total_pnl < 0 ? "neg" : undefined} />
            <Row k="Status" v={titleWords(lineageStatusLabel(lineage.data.current_status))} />
          </div>
        ) : (
          <p className="lm-empty">{lineage.isLoading ? "Reading lineage…" : `No lineage summary for ${ticker}.`}</p>
        )}
        {events.data?.events.length ? (
          <details className="lm-dt" style={{ marginTop: 8 }}>
            <summary>Lineage Events, {events.data.events.length}</summary>
            <table className="lm-tb">
              <tbody>
                {events.data.events.map((e, i) => (
                  <tr key={`${e.timestamp}:${e.kind}:${i}`}>
                    <td style={{ whiteSpace: "nowrap" }}>{dateTime(e.timestamp)}</td>
                    <td>{labelize(e.kind)}</td>
                    <td>{lineageEventSummary(e).replace(/ · /g, ", ")}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </details>
        ) : null}
      </section>
      <section className="lm-isec">
        <h3>Transactions</h3>
        {tx.length ? (
          <table className="lm-tb">
            <thead>
              <tr><th>When</th><th>Action</th><th className="r">Shares</th><th className="r">Price</th><th className="r">Value</th></tr>
            </thead>
            <tbody>
              {tx.slice(0, 10).map((x) => (
                <tr key={x.transaction_id} title={transactionContext(x, "No reason recorded.")}>
                  <td>{shortDate(x.date)}</td>
                  <td>{x.action === "BUY" ? "Buy" : "Sell"}</td>
                  <td className="r">{x.shares.toLocaleString("en-US")}</td>
                  <td className="r">{money(x.price)}</td>
                  <td className="r">{usd(x.total_value)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        ) : (
          <p className="lm-empty">None in the loaded transactions on this desk.</p>
        )}
      </section>
    </>
  );
}

function Candidate({ pid, ticker }: { pid: string; ticker: string }) {
  const watchlist = useWatchlist(pid);
  const quote = useCandidateQuote(pid, ticker);
  const info = useTickerInfo(pid, ticker);
  const stateQ = useDeskState(pid);
  const c = watchlist.data?.candidates?.find((x) => x.ticker.toUpperCase() === ticker);
  const held = (stateQ.data?.positions ?? []).some((p) => p.ticker.toUpperCase() === ticker);
  const move = quote.data?.prev_close ? ((quote.data.price - quote.data.prev_close) / quote.data.prev_close) * 100 : null;
  return (
    <>
      <div className="lm-ifacts">
        {quote.data ? <Fact value={money(quote.data.price)} label={move == null ? "Price" : `Price, ${pct(move)} Today`} tone={move == null ? undefined : move >= 0 ? "pos" : "neg"} /> : null}
        {c ? <Fact value={displayScore(c).value.toFixed(1)} label={displayScore(c).label} /> : null}
        {c?.score_delta != null ? <Fact value={`${c.score_delta >= 0 ? "+" : "−"}${Math.abs(c.score_delta).toFixed(1)}`} label="Score Change" tone={c.score_delta >= 0 ? "pos" : "neg"} /> : null}
        {c?.sector ? <Fact value={c.sector} label="Sector" /> : null}
        {c?.source ? <Fact value={titleWords(c.source)} label="Discovery Source" /> : null}
        {c?.added_date ? <Fact value={shortDate(c.added_date)} label="Added" /> : null}
        <Fact value={held ? "Held" : "Not Held"} label="On This Desk" />
      </div>
      {quote.isError ? <SourceError title="Quote Unavailable" error={quote.error} onRetry={() => quote.refetch()} /> : null}
      <Chart ticker={ticker} />
      <section className="lm-isec">
        <h3>Discovery Evidence</h3>
        {watchlist.isError ? (
          <SourceError title="Watchlist Unavailable" error={watchlist.error} onRetry={() => watchlist.refetch()} />
        ) : c ? (
          <>
            <div className="lm-cols">
              <Row k="Raw score" v={c.score.toFixed(1)} />
              <Row k="Blended score" v={c.blended != null ? c.blended.toFixed(1) : null} />
              <Row k="Social Heat" v={c.social_heat ? titleWords(c.social_heat) : null} />
              <Row k="Social Rank" v={c.social_rank != null ? String(c.social_rank) : null} />
              {quote.data ? <Row k="Previous Close" v={quote.data.prev_close == null ? null : money(quote.data.prev_close)} /> : null}
              {quote.data ? <Row k="Suggested Shares" v={quote.data.suggested_shares.toLocaleString("en-US")} /> : null}
            </div>
            {Object.entries((c as { factor_scores?: Record<string, number> }).factor_scores ?? {}).map(([k, v]) => <ScoreBar key={k} name={titleWords(k)} score={v} />)}
          </>
        ) : (
          <p className="lm-empty">{watchlist.isLoading ? "Reading the watchlist…" : `${ticker} isn’t on the current board.`}</p>
        )}
      </section>
      <Company q={info} title="Issuer Profile" ticker={ticker} />
      <section className="lm-isec">
        <h3>Discovery Rationale And Notes</h3>
        <p className="lm-empty">{c?.notes || "No notes were supplied for this candidate."}</p>
      </section>
    </>
  );
}

export default function PositionView({ pid, ticker: tickerProp, candidate }: { pid: string; ticker: string; candidate: boolean }) {
  const ticker = tickerProp.toUpperCase();
  return (
    <div className="lm-inspect" key={`${ticker}:${pid}`}>
      {candidate ? <Candidate pid={pid} ticker={ticker} /> : <Holding pid={pid} ticker={ticker} />}
    </div>
  );
}
