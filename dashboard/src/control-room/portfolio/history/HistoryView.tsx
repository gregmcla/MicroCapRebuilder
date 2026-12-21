import { useMemo, useState } from "react";
import type { Snapshot } from "../../../lib/types";
import { pct, sgn, usd } from "../../lib/format";
import { useDeskState, usePerformance, useSnapshotHistory, useTradeReviews } from "../../lib/hooks";
import { vsBenchmarkLabel } from "../../lib/vsBenchmark";
import { to } from "../../router";
import {
  filterSnapshots,
  rebaseSeries,
  snapshotFacts,
  sortClosedTrades,
  type HistoryRange,
} from "./derive";

const WIDTH = 920;
const HEIGHT = 210;

function linePath(values: number[], min: number, max: number): string {
  if (values.length < 2) return "";
  const span = max - min || 1;
  return values
    .map((value, index) => {
      const x = 8 + (index / (values.length - 1)) * (WIDTH - 16);
      const y = 10 + ((max - value) / span) * (HEIGHT - 28);
      return `${index ? "L" : "M"}${x.toFixed(1)} ${y.toFixed(1)}`;
    })
    .join(" ");
}

function HistoryCurve({ snapshots, range, loading }: { snapshots: Snapshot[]; range: HistoryRange; loading: boolean }) {
  if (snapshots.length < 2) {
    return loading ? (
      <div className="history-loading">Reading book snapshots…</div>
    ) : (
      <div className="history-empty">No multi-session history exists for {range}.</div>
    );
  }
  const equity = rebaseSeries(snapshots.map((snapshot) => snapshot.total_equity));
  const benchmarkRaw = snapshots
    .map((snapshot) => snapshot.benchmark_value)
    .filter((value): value is number => value != null && Number.isFinite(value));
  const benchmark =
    benchmarkRaw.length === snapshots.length ? rebaseSeries(benchmarkRaw) : [];
  const values = [...equity, ...benchmark];
  const min = Math.min(...values);
  const max = Math.max(...values);
  return (
    <figure className="history-curve">
      <svg viewBox={`0 0 ${WIDTH} ${HEIGHT}`} role="img" aria-label={`${range} portfolio equity`}>
        {[0, 1, 2, 3, 4].map((line) => (
          <line key={line} className="grid" x1="8" x2={WIDTH - 8} y1={12 + line * 43} y2={12 + line * 43} />
        ))}
        <path className="equity" d={linePath(equity, min, max)} />
        {benchmark.length === equity.length && benchmark.length > 1 ? (
          <path className="benchmark" d={linePath(benchmark, min, max)} />
        ) : null}
      </svg>
      <figcaption>
        <span><i className="equity" />Book</span>
        {benchmark.length === equity.length && benchmark.length > 1 ? <span><i className="benchmark" />Benchmark</span> : <span>Benchmark history incomplete</span>}
        <b>Indexed to 100 · {snapshots.length} recorded sessions · no interpolation</b>
      </figcaption>
    </figure>
  );
}

export default function HistoryView({ pid }: { pid: string }) {
  const stateQuery = useDeskState(pid);
  const performance = usePerformance(pid);
  const reviews = useTradeReviews(pid);
  const history = useSnapshotHistory(pid);
  const [range, setRange] = useState<HistoryRange>("3M");
  const state = stateQuery.data;
  // /state keeps only the last 30 sessions; the ranges, peak and drawdown read the whole history.
  const book = history.data ?? state?.snapshots;
  const snapshots = useMemo(() => filterSnapshots(book ?? [], range), [range, book]);
  const facts = snapshotFacts(book ?? [], state?.starting_capital);
  const trades = useMemo(
    () => sortClosedTrades(reviews.data?.trades ?? []),
    [reviews.data?.trades],
  );
  const metrics = performance.data?.metrics;
  // A fact with no value says "Reading…" until its source has answered, and "Unavailable" only after.
  const noBook = stateQuery.isLoading ? "Reading…" : "Unavailable";
  const noMetric = performance.isLoading ? "Reading…" : "Unavailable";

  return (
    <main className="history-surface" aria-label="Portfolio history">
      <header className="history-head">
        <div>
          <span className="microlabel">Portfolio record</span>
          <h1>History</h1>
          <p>Performance, completed trades, and raw book snapshots in chronological context.</p>
        </div>
        <div className="history-ranges" aria-label="History range">
          {(["1M", "3M", "YTD", "ALL"] as HistoryRange[]).map((value) => (
            <button key={value} type="button" className={range === value ? "on" : ""} onClick={() => setRange(value)}>
              {value}
            </button>
          ))}
        </div>
      </header>

      {stateQuery.isError ? (
        <div className="history-source-error">
          <b>Portfolio state unavailable</b>
          <span>{stateQuery.error instanceof Error ? stateQuery.error.message : "Unknown source error"}</span>
          <button type="button" onClick={() => stateQuery.refetch()}>Retry</button>
        </div>
      ) : null}

      <section className="history-performance">
        <div className="history-section-title">
          <span className="microlabel">Performance</span>
          <span>{range} · {stateQuery.isLoading ? "reading the book" : `through ${snapshots.at(-1)?.date ?? "no recorded session"}`}</span>
        </div>
        <div className="history-facts">
          <div><span>Starting capital</span><b>{facts.start == null ? noBook : usd(facts.start)}</b></div>
          <div><span>Current equity</span><b>{facts.current == null ? noBook : usd(facts.current)}</b></div>
          <div><span>Total return</span><b className={facts.returnPct == null ? "" : sgn(facts.returnPct)}>{facts.returnPct == null ? noBook : pct(facts.returnPct)}</b></div>
          <div><span>Peak equity</span><b>{facts.peak == null ? noBook : usd(facts.peak)}</b><small>{facts.peakDate || ""}</small></div>
          <div><span>Max drawdown</span><b className="neg">{facts.maxDrawdownPct == null ? noBook : pct(facts.maxDrawdownPct)}</b></div>
          <div><span>Sharpe</span><b>{metrics?.sharpe_ratio == null ? noMetric : metrics.sharpe_ratio.toFixed(2)}</b></div>
          <div><span>Benchmark return</span><b>{metrics?.benchmark_return_pct == null ? noMetric : pct(metrics.benchmark_return_pct)}</b></div>
          <div><span>{vsBenchmarkLabel(metrics)}</span><b className={metrics?.alpha_pct == null ? "" : sgn(metrics.alpha_pct)}>{metrics?.alpha_pct == null ? noMetric : pct(metrics.alpha_pct)}</b></div>
        </div>
        <HistoryCurve snapshots={snapshots} range={range} loading={stateQuery.isLoading || history.isLoading} />
        {performance.isError ? (
          <div className="history-source-error partial">
            <b>Analytics source unavailable; snapshot history remains live</b>
            <span>{performance.error instanceof Error ? performance.error.message : "Unknown analytics error"}</span>
            <button type="button" onClick={() => performance.refetch()}>Retry analytics</button>
          </div>
        ) : performance.isLoading ? (
          <div className="history-loading">Reading performance analytics…</div>
        ) : performance.data?.attribution ? (
          <blockquote className="history-attribution">{performance.data.attribution.narrative}</blockquote>
        ) : (
          <div className="history-partial-note">No attribution narrative is available for this portfolio.</div>
        )}
      </section>

      <section className="history-trades">
        <div className="history-section-title">
          <span className="microlabel">Completed trades</span>
          <span>{reviews.data ? `${trades.length} closed records` : "—"}</span>
        </div>
        {reviews.isError ? (
          <div className="history-source-error">
            <b>Completed-trade source unavailable</b>
            <span>{reviews.error instanceof Error ? reviews.error.message : "Unknown source error"}</span>
            <button type="button" onClick={() => reviews.refetch()}>Retry trades</button>
          </div>
        ) : reviews.isLoading ? (
          <div className="history-loading">Reading completed trades…</div>
        ) : trades.length ? (
          <div className="history-trade-list">
            {trades.map((trade) => (
              <article key={trade.trade_id}>
                <a className="history-trade-main" href={to.position(pid, trade.ticker, "history")}>
                  <span className="ticker">{trade.ticker}</span>
                  <span>{trade.exit_date}</span>
                  <span>{trade.holding_days}d held</span>
                  <b className={trade.pnl_pct == null ? "" : sgn(trade.pnl_pct)}>
                    {trade.pnl_pct == null ? "P&L unavailable" : pct(trade.pnl_pct)}
                  </b>
                  <span>{trade.exit_reason || "Exit reason unavailable"}</span>
                </a>
                <details>
                  <summary>Decision context</summary>
                  <div>
                    <p><b>Entry:</b> {trade.entry_ai_reasoning || "Entry reasoning unavailable."}</p>
                    <p><b>Exit:</b> {trade.exit_ai_reasoning || "Exit reasoning unavailable."}</p>
                    <p><b>Review:</b> {trade.summary || trade.recommendation || "Review unavailable."}</p>
                    <a href={to.intelligence(pid, "record", { ticker: trade.ticker })}>Open decision record →</a>
                  </div>
                </details>
              </article>
            ))}
          </div>
        ) : (
          <div className="history-empty">No completed trades are recorded yet.</div>
        )}
      </section>

      <section className="history-snapshots">
        <div className="history-section-title">
          <span className="microlabel">Raw snapshots</span>
          <span>{state ? `${snapshots.length} book records in ${range === "ALL" ? "all history" : `the last ${range}`}` : "—"}</span>
        </div>
        {stateQuery.isLoading ? (
          <div className="history-loading">Reading book snapshots…</div>
        ) : snapshots.length ? (
          <div className="history-snapshot-table">
            <div className="head"><span>Date</span><span>Equity</span><span>Cash</span><span>Positions</span><span>Day P&L</span><span>Day %</span></div>
            {[...snapshots].reverse().map((snapshot) => (
              <div key={snapshot.date}>
                <span>{snapshot.date}</span>
                <span>{usd(snapshot.total_equity)}</span>
                <span>{usd(snapshot.cash)}</span>
                <span>{usd(snapshot.positions_value)}</span>
                <span className={sgn(snapshot.day_pnl)}>{usd(snapshot.day_pnl, { sign: true })}</span>
                <span className={sgn(snapshot.day_pnl_pct)}>{pct(snapshot.day_pnl_pct)}</span>
              </div>
            ))}
          </div>
        ) : (
          <div className="history-empty">No historical snapshots are recorded.</div>
        )}
      </section>
    </main>
  );
}
