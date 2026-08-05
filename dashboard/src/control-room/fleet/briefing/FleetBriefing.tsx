import { useId, useMemo, useState } from "react";
import type {
  CrossPortfolioMover,
  DigestData,
  DigestPortfolio,
  DnaCluster,
  ModelCohortStats,
  ModelComparisonResponse,
  OverviewData,
  PortfolioSummary,
} from "../../../lib/types";
import { pct, sgn, usd } from "../../lib/format";
import { useDigest, useDnaCluster, useModelComparison, useOverview } from "../../lib/hooks";
import { to, type FleetBriefingSection } from "../../router";
import ContextDrawer from "../../shell/ContextDrawer";
import {
  fleetBookFacts,
  groupTickerExposure,
  modelSampleLabel,
  normalizeIndexSeries,
  sortDigestPortfolios,
  type BriefingRange,
  type ComparisonSort,
} from "./derive";

const RANGES: BriefingRange[] = ["1W", "1M", "3M", "YTD", "ALL"];
const SECTIONS: FleetBriefingSection[] = ["summary", "performance", "exposure", "learning"];

function SourceNotice({
  loading,
  error,
  source,
}: {
  loading: boolean;
  error: unknown;
  source: string;
}) {
  if (loading) return <div className="brief-source loading">LOADING {source.toUpperCase()}…</div>;
  if (error) {
    return (
      <div className="brief-source error">
        {source.toUpperCase()} UNAVAILABLE ·{" "}
        {error instanceof Error ? error.message : "source request failed"}
      </div>
    );
  }
  return null;
}

export function RangeControl({
  value,
  onChange,
}: {
  value: BriefingRange;
  onChange: (value: BriefingRange) => void;
}) {
  return (
    <div className="brief-range" aria-label="Performance range">
      <span className="microlabel">Range</span>
      {RANGES.map((range) => (
        <button
          key={range}
          className={range === value ? "on" : ""}
          onClick={() => onChange(range)}
          aria-pressed={range === value}
        >
          {range}
        </button>
      ))}
    </div>
  );
}

function seriesPath(values: number[], min: number, max: number): string {
  if (values.length < 2) return "";
  const span = max - min || 1;
  return values
    .map((value, index) => {
      const x = (index / (values.length - 1)) * 100;
      const y = 92 - ((value - min) / span) * 82;
      return `${index === 0 ? "M" : "L"}${x.toFixed(2)},${y.toFixed(2)}`;
    })
    .join(" ");
}

function areaBetweenSeries(first: number[], second: number[], min: number, max: number): string {
  if (first.length < 2 || second.length < 2) return "";
  const span = max - min || 1;
  const points = (values: number[]) => values.map((value, index) => ({
    x: (index / (values.length - 1)) * 100,
    y: 92 - ((value - min) / span) * 82,
  }));
  const upper = points(first);
  const lower = points(second).reverse();
  return [...upper, ...lower]
    .map((point, index) => `${index === 0 ? "M" : "L"}${point.x.toFixed(2)},${point.y.toFixed(2)}`)
    .join(" ") + " Z";
}

export function FleetCurve({
  book,
  spy,
  range,
  compact = false,
  axisLabels,
}: {
  book: number[];
  spy: number[];
  range: string;
  compact?: boolean;
  axisLabels?: string[];
}) {
  const paintId = useId().replace(/:/g, "");
  const bookReturn = normalizeIndexSeries(book);
  const spyReturn = normalizeIndexSeries(spy);
  const all = [...bookReturn, ...spyReturn];
  if (bookReturn.length < 2) {
    return (
      <div className={`brief-empty${compact ? " compact" : ""}`}>
        No aggregate history is available for {range}. Missing histories are not zero-filled.
      </div>
    );
  }
  const dataMin = Math.min(...all, 0);
  const dataMax = Math.max(...all, 0);
  const min = dataMin;
  const max = dataMax;
  const axisTicks = axisLabels
    ? [0, 0.25, 0.5, 0.75, 1].map((step) => max - ((max - min) * step))
    : null;
  const bookPath = seriesPath(bookReturn, min, max);
  const spyPath = seriesPath(spyReturn, min, max);
  const bookAreaPath = bookPath ? `${bookPath} L100,100 L0,100 Z` : "";
  const lastBook = bookReturn[bookReturn.length - 1];
  const lastSpy = spyReturn.length ? spyReturn[spyReturn.length - 1] : null;
  const alpha = lastSpy == null ? null : lastBook - lastSpy;
  const alphaPath = lastSpy == null ? "" : areaBetweenSeries(bookReturn, spyReturn, min, max);
  const lastBookY = 92 - ((lastBook - min) / (max - min || 1)) * 82;
  const zeroY = 92 - ((0 - min) / (max - min || 1)) * 82;

  return (
    <div className={`brief-curve${compact ? " compact" : ""}${axisLabels ? " with-axes" : ""}`}>
      <div className="brief-curve-legend">
        <span className="brief-signal-label"><i className="book" />BOOK <b className={sgn(lastBook)}>{pct(lastBook)}</b></span>
        {lastSpy != null ? (
          <span><i className="spy" />SPY <b className={sgn(lastSpy)}>{pct(lastSpy)}</b></span>
        ) : (
          <span className="muted">SPY HISTORY UNAVAILABLE</span>
        )}
        {alpha != null ? (
          <span className={`brief-alpha-readout ${sgn(alpha)}`}>
            <small>ALPHA</small>
            <b>{alpha >= 0 ? "+" : ""}{alpha.toFixed(2)} PTS</b>
          </span>
        ) : null}
        <span className="range">{range} · {bookReturn.length} SESSIONS</span>
      </div>
      <div className="brief-curve-plot">
        {axisTicks ? (
          <div className="brief-curve-y-axis" aria-hidden="true">
            {axisTicks.map((tick, index) => (
              <span key={`${index}:${tick}`}>{pct(tick, { dp: 0 })}</span>
            ))}
          </div>
        ) : null}
        <div className="brief-curve-stage">
          <svg viewBox="0 0 100 100" preserveAspectRatio="none" role="img" aria-label={`${range} fleet performance`}>
            <defs>
              <linearGradient id={`${paintId}-book-area`} x1="0" x2="0" y1="0" y2="1">
                <stop offset="0%" stopColor="#A896FF" stopOpacity="0.18" />
                <stop offset="52%" stopColor="#795EFF" stopOpacity="0.045" />
                <stop offset="100%" stopColor="#A896FF" stopOpacity="0" />
              </linearGradient>
              <linearGradient id={`${paintId}-alpha-area`} x1="0" x2="1" y1="0" y2="0">
                <stop offset="0%" stopColor="#A896FF" stopOpacity="0.02" />
                <stop offset="62%" stopColor="#B9A9FF" stopOpacity="0.12" />
                <stop offset="100%" stopColor={alpha != null && alpha < 0 ? "#E97364" : "#5FC093"} stopOpacity="0.30" />
              </linearGradient>
              <filter id={`${paintId}-book-glow`} x="-10%" y="-30%" width="120%" height="160%">
                <feGaussianBlur stdDeviation="1.35" />
              </filter>
            </defs>
            <path
              className="book-area"
              d={bookAreaPath}
              style={{ fill: `url(#${paintId}-book-area)` }}
            />
            {alphaPath ? (
              <path
                className={`alpha-field ${sgn(alpha ?? 0)}`}
                d={alphaPath}
                style={{ fill: `url(#${paintId}-alpha-area)` }}
              />
            ) : null}
            <line className="zero" x1="0" x2="100" y1={zeroY} y2={zeroY} />
            <line className="current" x1="99.88" x2="99.88" y1="5" y2="96" />
            <path className="spy" d={spyPath} />
            <path className="book-glow" d={bookPath} filter={`url(#${paintId}-book-glow)`} />
            <path className="book" pathLength={1} d={bookPath} />
          </svg>
          <span className="brief-current-point" style={{ top: `${lastBookY}%` }} aria-hidden="true">
            <i />
            <b>{pct(lastBook)}</b>
          </span>
        </div>
        {axisLabels ? (
          <div className="brief-curve-x-axis" aria-hidden="true">
            {axisLabels.map((label) => <span key={label}>{label}</span>)}
          </div>
        ) : null}
      </div>
    </div>
  );
}

function BookFacts({ overview }: { overview: OverviewData | undefined }) {
  const facts = fleetBookFacts(overview);
  if (!facts) return <div className="brief-facts loading" aria-label="Loading fleet totals" />;
  const rows = [
    { label: "Total equity", value: usd(facts.equity) },
    { label: "Starting capital", value: usd(facts.startingCapital) },
    { label: "All-time P&L", value: usd(facts.allTimePnl, { sign: true }), sign: sgn(facts.allTimePnl) },
    { label: "Return", value: pct(facts.returnPct), sign: sgn(facts.returnPct) },
    { label: "Return on invested", value: pct(facts.roicPct), sign: sgn(facts.roicPct) },
    { label: "Deployed", value: usd(facts.deployed) },
    { label: "Cash", value: usd(facts.cash) },
    { label: "Positions / active", value: `${facts.positions} / ${facts.activePortfolios}` },
  ];
  return (
    <dl className="brief-facts">
      {rows.map((row) => (
        <div key={row.label}>
          <dt>{row.label}</dt>
          <dd className={`mono${row.sign ? ` ${row.sign}` : ""}`}>
            {row.value}
          </dd>
        </div>
      ))}
    </dl>
  );
}

function ComparisonTable({
  rows,
  sort,
  onSort,
  limit,
}: {
  rows: DigestPortfolio[];
  sort: ComparisonSort;
  onSort: (sort: ComparisonSort) => void;
  limit?: number;
}) {
  const sorted = sortDigestPortfolios(rows.filter((row) => !row.error), sort);
  const shown = limit ? sorted.slice(0, limit) : sorted;
  return (
    <section className="brief-section">
      <div className="brief-section-head">
        <div>
          <span className="microlabel">Portfolio comparison</span>
          <h3>{shown.length} verified portfolios</h3>
        </div>
        <div className="brief-sort" aria-label="Sort portfolio comparison">
          {(["working", "today", "equity", "name"] as ComparisonSort[]).map((item) => (
            <button
              key={item}
              className={sort === item ? "on" : ""}
              onClick={() => onSort(item)}
              aria-pressed={sort === item}
            >
              {item}
            </button>
          ))}
        </div>
      </div>
      <div className="brief-compare" role="table" aria-label="Portfolio comparison">
        <div className="brief-compare-head" role="row">
          <span>Portfolio</span><span>Equity</span><span>Today</span><span>Total</span><span>Vs bench</span>
        </div>
        {shown.map((row, index) => (
          <a className="brief-compare-row" role="row" href={to.desk(row.id)} key={row.id}>
            <span className="name">
              <i>{String(index + 1).padStart(2, "0")}</i>
              <b>{row.name}</b>
              <small>{row.trend} · {row.bench_symbol || "benchmark"}</small>
            </span>
            <span className="mono">{usd(row.equity, { compact: true })}</span>
            <span className={`mono ${sgn(row.day_pct)}`}>{pct(row.day_pct)}</span>
            <span className={`mono ${sgn(row.total_pct)}`}>{pct(row.total_pct)}</span>
            <span className={`mono ${sgn(row.vs_bench_pct)}`}>{pct(row.vs_bench_pct)}</span>
          </a>
        ))}
      </div>
    </section>
  );
}

function Movers({
  top,
  bottom,
}: {
  top: CrossPortfolioMover[];
  bottom: CrossPortfolioMover[];
}) {
  const column = (label: string, rows: CrossPortfolioMover[]) => (
    <div>
      <span className="microlabel">{label}</span>
      {rows.length ? rows.map((row) => (
        <a
          className="brief-mover"
          key={`${row.portfolio_id}:${row.ticker}`}
          href={to.position(row.portfolio_id, row.ticker)}
        >
          <span><b>{row.ticker}</b><small>{row.portfolio_name}</small></span>
          <span className={`mono ${sgn(row.pnl_pct)}`}>{pct(row.pnl_pct)}</span>
        </a>
      )) : <p className="brief-inline-empty">No verified movers.</p>}
    </div>
  );
  return (
    <section className="brief-movers">
      {column("Top positions", top)}
      {column("Bottom positions", bottom)}
    </section>
  );
}

function Recap({ digest }: { digest: DigestData }) {
  const { recap } = digest;
  return (
    <section className="brief-recap">
      <span className="microlabel">Since yesterday’s close</span>
      <div className="brief-recap-grid">
        <div><b>{recap.buys.count}</b><span>Buys</span><small>{usd(recap.buys.deployed)} deployed</small></div>
        <div><b>{recap.exits.count}</b><span>Exits</span><small>Recorded transactions</small></div>
        <div><b>{recap.regime.label}</b><span>Regime</span><small>{recap.regime.risk > 0 ? `Risk ${recap.regime.risk}` : "Risk score unavailable"}</small></div>
      </div>
      <div className="brief-swings">
        {recap.swings.length ? recap.swings.map((swing) => (
          <span key={swing.ticker}><b>{swing.ticker}</b> <i className={sgn(swing.pct)}>{pct(swing.pct)}</i></span>
        )) : <span>No verified swings.</span>}
      </div>
    </section>
  );
}

function SummaryView({
  overview,
  digest,
  sort,
  setSort,
}: {
  overview: OverviewData | undefined;
  digest: DigestData | undefined;
  sort: ComparisonSort;
  setSort: (sort: ComparisonSort) => void;
}) {
  return (
    <div className="brief-stack">
      <BookFacts overview={overview} />
      {digest ? (
        <>
          <FleetCurve book={digest.book.curve.book} spy={digest.book.curve.spy} range={digest.book.curve.range} compact />
          <div className="brief-health">
            <span className="microlabel">Portfolio health</span>
            <b>{digest.book.health.green} POSITIVE</b>
            <b className={digest.book.health.red ? "neg" : ""}>{digest.book.health.red} NEGATIVE</b>
            <span>Day {usd(digest.book.day_pnl, { sign: true })} · {pct(digest.book.day_pnl_pct)}</span>
          </div>
          <ComparisonTable rows={digest.portfolios} sort={sort} onSort={setSort} limit={8} />
          <Recap digest={digest} />
        </>
      ) : null}
      {overview ? <Movers top={overview.top_movers} bottom={overview.bottom_movers} /> : null}
    </div>
  );
}

function PortfolioSpark({ row }: { row: DigestPortfolio }) {
  const normalized = normalizeIndexSeries(row.sparkline ?? []);
  if (!normalized.length) return <span className="brief-spark empty">NO 30D HISTORY</span>;
  const min = Math.min(...normalized);
  const max = Math.max(...normalized);
  return (
    <svg className="brief-spark" viewBox="0 0 100 100" preserveAspectRatio="none" aria-label={`${row.name} 30-session path`}>
      <path className={sgn(normalized[normalized.length - 1])} d={seriesPath(normalized, min, max)} />
    </svg>
  );
}

function PerformanceView({
  digest,
  sort,
  setSort,
}: {
  digest: DigestData | undefined;
  sort: ComparisonSort;
  setSort: (sort: ComparisonSort) => void;
}) {
  if (!digest) return null;
  const verified = sortDigestPortfolios(digest.portfolios.filter((row) => !row.error), sort);
  return (
    <div className="brief-stack">
      <section className="brief-section">
        <div className="brief-section-head">
          <div>
            <span className="microlabel">Capital-flow-neutral index</span>
            <h3>Book versus SPY</h3>
          </div>
          <span className={`brief-alpha mono ${sgn(digest.book.vs_spy_alltime_pct)}`}>
            ALPHA {pct(digest.book.vs_spy_alltime_pct)}
          </span>
        </div>
        <FleetCurve book={digest.book.curve.book} spy={digest.book.curve.spy} range={digest.book.curve.range} />
      </section>
      <section className="brief-section">
        <div className="brief-section-head">
          <div>
            <span className="microlabel">Portfolio paths</span>
            <h3>30-session strips</h3>
          </div>
          <span className="brief-source-tag">FIXED 30D SOURCE WINDOW</span>
        </div>
        <div className="brief-paths">
          {verified.map((row) => (
            <a href={to.desk(row.id)} key={row.id}>
              <span><b>{row.name}</b><small>{row.trend} · vs {row.bench_symbol}</small></span>
              <PortfolioSpark row={row} />
              <span className={`mono ${sgn(row.vs_bench_pct)}`}>{pct(row.vs_bench_pct)}</span>
            </a>
          ))}
        </div>
      </section>
      <ComparisonTable rows={digest.portfolios} sort={sort} onSort={setSort} />
    </div>
  );
}

function portfolioPositions(
  positions: CrossPortfolioMover[],
  portfolio: PortfolioSummary,
): CrossPortfolioMover[] {
  return positions
    .filter((position) => position.portfolio_id === portfolio.id && Number(position.market_value) > 0)
    .sort((a, b) => Number(b.market_value) - Number(a.market_value));
}

function ExposureView({ overview }: { overview: OverviewData | undefined }) {
  if (!overview) return null;
  const portfolios = overview.portfolios.filter((portfolio) => portfolio.status !== "retired");
  const shared = groupTickerExposure(overview.all_positions, overview.total_equity);
  return (
    <div className="brief-stack">
      <section className="brief-section">
        <div className="brief-section-head">
          <div>
            <span className="microlabel">Verified allocation field</span>
            <h3>Portfolio waveforms</h3>
          </div>
          <span className="brief-source-tag">{overview.all_positions.length} POSITIONS</span>
        </div>
        <p className="brief-caption">
          Width is share of each portfolio’s verified position value. Select a ticker to inspect it.
        </p>
        <div className="brief-exposure-lanes">
          {portfolios.map((portfolio) => {
            const positions = portfolioPositions(overview.all_positions, portfolio);
            const total = positions.reduce((sum, row) => sum + Number(row.market_value || 0), 0);
            return (
              <div className="brief-exposure-lane" key={portfolio.id}>
                <a className="label" href={to.desk(portfolio.id)}>
                  <b>{portfolio.name}</b>
                  <span>{portfolio.num_positions} positions · {pct(portfolio.deployed_pct, { sign: false })} deployed</span>
                </a>
                <div className="segments">
                  {positions.length ? positions.slice(0, 10).map((position) => {
                    const width = total > 0 ? (Number(position.market_value) / total) * 100 : 0;
                    return (
                      <a
                        key={position.ticker}
                        href={to.position(portfolio.id, position.ticker)}
                        style={{ width: `${Math.max(width, 1.5)}%` }}
                        title={`${position.ticker} · ${pct(width, { sign: false })} of invested value`}
                      >
                        {width >= 8 ? position.ticker : ""}
                      </a>
                    );
                  }) : <span className="empty">NO VERIFIED POSITIONS</span>}
                </div>
              </div>
            );
          })}
        </div>
      </section>
      <section className="brief-section">
        <div className="brief-section-head">
          <div>
            <span className="microlabel">Shared-name concentration</span>
            <h3>Largest fleet exposures</h3>
          </div>
          <span className="brief-source-tag">MARKET VALUE / FLEET EQUITY</span>
        </div>
        <div className="brief-concentration">
          {shared.slice(0, 12).map((row) => (
            <div key={row.ticker}>
              <b>{row.ticker}</b>
              <span className="track"><i style={{ width: `${Math.min(100, (row.fleetPct ?? 0) * 10)}%` }} /></span>
              <span className="mono">{row.fleetPct == null ? "—" : pct(row.fleetPct, { sign: false })}</span>
              <small>{row.portfolios.length} {row.portfolios.length === 1 ? "portfolio" : "portfolios"}</small>
            </div>
          ))}
        </div>
        <p className="brief-integrity">
          Sector taxonomy is not present in the overview contract. This view shows verified portfolio,
          ticker, market-value, and concentration data only.
        </p>
      </section>
    </div>
  );
}

function DnaPlot({ cluster }: { cluster: DnaCluster }) {
  const points = cluster.portfolios;
  if (!points.length) return <div className="brief-empty">No portfolio DNA points are available.</div>;
  const xs = points.map((point) => point.x);
  const ys = points.map((point) => point.y);
  const minX = Math.min(...xs);
  const maxX = Math.max(...xs);
  const minY = Math.min(...ys);
  const maxY = Math.max(...ys);
  const x = (value: number) => 44 + ((value - minX) / (maxX - minX || 1)) * 512;
  const y = (value: number) => 226 - ((value - minY) / (maxY - minY || 1)) * 190;
  const placedLabels: Array<{ left: number; right: number; y: number }> = [];
  const plotted = points.map((point, index) => {
    const pointX = x(point.x);
    const pointY = y(point.y);
    const anchor: "start" | "end" = pointX > 455 ? "end" : "start";
    const labelX = pointX + (anchor === "start" ? 11 : -11);
    const labelWidth = Math.min(126, Math.max(34, point.name.length * 5.2));
    const left = anchor === "start" ? labelX : labelX - labelWidth;
    const right = anchor === "start" ? labelX + labelWidth : labelX;
    let labelY = pointY + 4;
    const direction = pointY > 214 ? -1 : 1;
    while (placedLabels.some((label) => left < label.right && right > label.left && Math.abs(labelY - label.y) < 13)) {
      labelY += direction * 14;
    }
    placedLabels.push({ left, right, y: labelY });
    return { point, index, pointX, pointY, anchor, labelX, labelY };
  });
  return (
    <svg className="brief-dna-plot" viewBox="0 0 600 260" role="img" aria-label={`${cluster.mode} strategy DNA cluster`}>
      {[1, 2, 3].map((line) => (
        <g key={line}>
          <line x1={line * 150} x2={line * 150} y1="16" y2="244" />
          <line x1="22" x2="578" y1={line * 65} y2={line * 65} />
        </g>
      ))}
      {plotted.map(({ point, index, pointX, pointY, anchor, labelX, labelY }) => (
        <a href={to.desk(point.id)} key={point.id}>
          <circle cx={pointX} cy={pointY} r="7" className={index === 0 ? "lead" : ""}>
            <title>{point.name} · confidence {pct(point.genome.confidence * 100, { sign: false })}</title>
          </circle>
          <text x={labelX} y={labelY} textAnchor={anchor}>{point.name}</text>
        </a>
      ))}
    </svg>
  );
}

function ModelColumn({ label, stats }: { label: string; stats: ModelCohortStats }) {
  return (
    <div className="brief-model-column">
      <span className="microlabel">{label}</span>
      <h4>{stats.model || "Unknown model"}</h4>
      <div className="brief-model-sample">{modelSampleLabel(stats)}</div>
      <dl>
        <div><dt>Buys</dt><dd>{stats.buys}</dd></div>
        <div><dt>Wins / losses</dt><dd>{stats.wins} / {stats.losses}</dd></div>
        <div><dt>Win rate</dt><dd>{pct(stats.win_rate_pct, { sign: false })}</dd></div>
        <div><dt>Total P&L</dt><dd className={sgn(stats.total_pnl)}>{usd(stats.total_pnl, { sign: true })}</dd></div>
        <div><dt>Average / trade</dt><dd className={sgn(stats.avg_per_trade_return_pct)}>{pct(stats.avg_per_trade_return_pct)}</dd></div>
        <div><dt>Average hold</dt><dd>{stats.avg_holding_days.toFixed(1)}d</dd></div>
      </dl>
    </div>
  );
}

function ModelComparison({ data }: { data: ModelComparisonResponse }) {
  return (
    <div className="brief-model-comparison">
      <div className="brief-section-head">
        <div>
          <span className="microlabel">Experiment record</span>
          <h3>{data.attribution === "sell" ? "Exit-decision attribution" : "Entry-decision attribution"}</h3>
        </div>
        <span className="brief-source-tag">
          {data.days_remaining > 0 ? `${data.days_remaining} DAYS REMAIN` : "EXPERIMENT WINDOW COMPLETE"}
        </span>
      </div>
      <div className="brief-model-grid">
        <ModelColumn label="Baseline" stats={data.baseline} />
        <ModelColumn label="Challenger" stats={data.challenger} />
      </div>
      <p className="brief-integrity">
        {data.portfolios_included.length} portfolios · {usd(data.total_starting_capital)} starting capital ·
        attribution changes the decision being evaluated, not the underlying trade record.
      </p>
    </div>
  );
}

function LearningView() {
  const [mode, setMode] = useState<"stated" | "measured">("stated");
  const [attribution, setAttribution] = useState<"sell" | "buy">("sell");
  const dna = useDnaCluster(mode);
  const models = useModelComparison(attribution);
  return (
    <div className="brief-stack">
      <section className="brief-section">
        <div className="brief-section-head">
          <div>
            <span className="microlabel">Cross-portfolio DNA</span>
            <h3>{mode === "stated" ? "Mandate geometry" : "Measured behavior"}</h3>
          </div>
          <div className="brief-toggle" aria-label="DNA mode">
            {(["stated", "measured"] as const).map((item) => (
              <button key={item} className={mode === item ? "on" : ""} onClick={() => setMode(item)} aria-pressed={mode === item}>
                {item}
              </button>
            ))}
          </div>
        </div>
        <SourceNotice loading={dna.isLoading} error={dna.error} source="DNA cluster" />
        {dna.data ? (
          <>
            <DnaPlot cluster={dna.data} />
            <p className="brief-integrity">
              PCA variance explained · PC1 {pct(dna.data.variance_explained[0] * 100, { sign: false })} ·
              PC2 {pct(dna.data.variance_explained[1] * 100, { sign: false })}. Distance indicates similarity, not quality.
            </p>
          </>
        ) : null}
      </section>
      <section className="brief-section">
        <div className="brief-section-head">
          <div>
            <span className="microlabel">Model comparison</span>
            <h3>Which decision receives the P&L?</h3>
          </div>
          <div className="brief-toggle" aria-label="Model attribution">
            <button className={attribution === "sell" ? "on" : ""} onClick={() => setAttribution("sell")} aria-pressed={attribution === "sell"}>sell</button>
            <button className={attribution === "buy" ? "on" : ""} onClick={() => setAttribution("buy")} aria-pressed={attribution === "buy"}>buy</button>
          </div>
        </div>
        <SourceNotice loading={models.isLoading} error={models.error} source="model comparison" />
        {models.data ? <ModelComparison data={models.data} /> : null}
      </section>
    </div>
  );
}

export function FleetBriefingBody({
  section,
  showTabs = true,
  className = "",
}: {
  section: FleetBriefingSection;
  showTabs?: boolean;
  className?: string;
}) {
  const [range, setRange] = useState<BriefingRange>("3M");
  const [sort, setSort] = useState<ComparisonSort>("working");
  const overview = useOverview();
  const digest = useDigest(range);
  const digestNeeded = section === "summary" || section === "performance";

  const digestErrors = useMemo(
    () => digestNeeded ? <SourceNotice loading={digest.isLoading} error={digest.error} source="digest" /> : null,
    [digest.error, digest.isLoading, digestNeeded],
  );

  return (
    <div className={`fleet-briefing-body${className ? ` ${className}` : ""}`}>
      {showTabs ? <nav className="drawer-tabs" aria-label="Fleet Briefing section">
        {SECTIONS.map((item) => (
          <a
            key={item}
            className={item === section ? "on" : ""}
            href={to.fleetBriefing(item)}
            aria-current={item === section ? "page" : undefined}
          >
            {item}
          </a>
        ))}
      </nav> : null}
      {(section === "summary" || section === "performance") ? <RangeControl value={range} onChange={setRange} /> : null}
      {digestErrors}
      {overview.error && section !== "learning" ? (
        <SourceNotice loading={false} error={overview.error} source="portfolio overview" />
      ) : null}
      {section === "summary" ? (
        <SummaryView overview={overview.data} digest={digest.data} sort={sort} setSort={setSort} />
      ) : section === "performance" ? (
        <PerformanceView digest={digest.data} sort={sort} setSort={setSort} />
      ) : section === "exposure" ? (
        <ExposureView overview={overview.data} />
      ) : (
        <LearningView />
      )}
    </div>
  );
}

export default function FleetBriefing({ section }: { section: FleetBriefingSection }) {
  const title = section === "summary" ? "Fleet Briefing" : `Fleet ${section[0].toUpperCase()}${section.slice(1)}`;
  return (
    <ContextDrawer
      eyebrow="All portfolios"
      title={title}
      meta={`LIVE SOURCES · ${section.toUpperCase()}`}
      backHref={to.fleet}
      wide
    >
      <FleetBriefingBody section={section} />
    </ContextDrawer>
  );
}
