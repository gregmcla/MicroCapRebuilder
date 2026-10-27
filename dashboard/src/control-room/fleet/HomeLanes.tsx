/** Home as one instrument: the fleet's history drawn large with every PM
 * decision marked beneath it, then each desk as a compact instrument whose
 * whole book is one bar. The next move is stated in one line, top right. */
import { useMemo, useState, type CSSProperties, type MouseEvent } from "react";
import type { OverviewData, PortfolioState, PortfolioSummary } from "../../lib/types";
import { isHot, stopDistance } from "../lib/derive";
import { pct, sgn, usd } from "../lib/format";
import { useDigest } from "../lib/hooks";
import type { Obligation } from "../lib/types";
import { to } from "../router";
import { glassPointer } from "../lib/glassPointer";
import {
  DESK_HUES,
  lastSession,
  sessionDates,
  sessionLabel,
  snapshotSeries,
  type DeskSignal,
} from "./homeModel";

type Range = "3M" | "YTD" | "ALL";
const RANGES: Range[] = ["3M", "YTD", "ALL"];
// A little air between the last session and the right edge.
const AFTER = 0.02;

function NextMove({
  desks,
  stateById,
  obligations,
}: {
  desks: PortfolioSummary[];
  stateById: Map<string, PortfolioState>;
  obligations: Obligation[];
}) {
  const review = obligations.find((o) => o.kind === "pending_batch");
  if (review) {
    const n = review.batch?.total ?? 0;
    return (
      <a className="lanes-next review" href={to.review(review.portfolio_id)}>
        <i aria-hidden="true" />
        <span>
          <b>{review.name}</b> has {n || "new"} trade{n === 1 ? "" : "s"} waiting for you
        </span>
        <em>Review and commit</em>
      </a>
    );
  }
  const running = obligations.find((o) => o.kind === "analysis_running");
  if (running)
    return (
      <a className="lanes-next running" href={to.observatory(running.portfolio_id, "running")}>
        <i aria-hidden="true" />
        <span>
          <b>{running.name}</b> is analyzing now
        </span>
        <em>Watch</em>
      </a>
    );
  let worst: { desk: PortfolioSummary; ticker: string; gap: number; pnl: number } | null = null;
  for (const desk of desks)
    for (const p of (stateById.get(desk.id)?.positions ?? []).filter(isHot)) {
      const gap = stopDistance(p) ?? Infinity;
      if (!worst || gap < worst.gap) worst = { desk, ticker: p.ticker, gap, pnl: p.unrealized_pnl };
    }
  if (worst)
    return (
      <a className="lanes-next risk" href={to.desk(worst.desk.id)}>
        <i aria-hidden="true" />
        <span>
          <b>{worst.ticker}</b> in {worst.desk.name} is {Math.abs(worst.gap).toFixed(1)}%{" "}
          {worst.gap < 0 ? "below" : "above"} its stop,{" "}
          {usd(worst.pnl, { compact: true, sign: true })}
        </span>
        <em>Open desk</em>
      </a>
    );
  return (
    <span className="lanes-next calm">
      <i aria-hidden="true" />
      <span>Nothing needs you</span>
    </span>
  );
}

function FleetHero({
  overview,
  desks,
  stateById,
  obligations,
  marketOpen,
}: {
  overview: OverviewData | undefined;
  desks: PortfolioSummary[];
  stateById: Map<string, PortfolioState>;
  obligations: Obligation[];
  marketOpen: boolean;
}) {
  const [range, setRange] = useState<Range>("ALL");
  const digest = useDigest(range);
  const book = digest.data?.book.curve.book ?? [];
  const spy = digest.data?.book.curve.spy ?? [];
  const n = book.length;
  const dates = useMemo(() => sessionDates(n), [n]);
  const W = 1000,
    H = 300;
  const all = [...book, ...spy];
  const lo = Math.min(...all, 100),
    hi = Math.max(...all, 100);
  const span = hi - lo || 1;
  const xOf = (i: number) => (i / (n - 1 + AFTER)) * W;
  const yOf = (v: number) => H - 12 - ((v - lo) / span) * (H * 0.6);
  const path = (series: number[]) => series.map((v, i) => `${i ? "L" : "M"}${xOf(i).toFixed(1)} ${yOf(v).toFixed(1)}`).join(" ");
  const bookEnd = book.at(-1) ?? 100,
    spyEnd = spy.at(-1) ?? 100;

  const sessions = desks.map((d) => lastSession(stateById.get(d.id)?.snapshots)).filter((s): s is NonNullable<typeof s> => !!s);
  const lastDate = sessions.map((s) => s.date).sort().at(-1);
  const lastPnl = sessions.filter((s) => s.date === lastDate).reduce((sum, s) => sum + s.day_pnl, 0);
  const startLabel = dates[0]?.toLocaleDateString("en-US", { month: "short", day: "numeric" });

  return (
    <section className="lanes-hero" aria-label="Fleet">
      <div className="lanes-hero-top">
        <div className="lanes-total">
          <span className="lanes-kicker">Fleet equity</span>
          <strong>{overview ? usd(overview.total_equity) : "—"}</strong>
          {overview && (
            <p>
              <span className="fact">
                <b className={sgn(overview.total_all_time_pnl)}>{usd(overview.total_all_time_pnl, { sign: true })}</b>
                all time ({pct(overview.total_return_pct)})
              </span>
              {marketOpen ? (
                <span className="fact">
                  <b className={sgn(overview.total_day_pnl)}>{usd(overview.total_day_pnl, { sign: true })}</b>
                  today
                </span>
              ) : lastDate ? (
                <span className="fact">
                  <b className={sgn(lastPnl)}>{usd(lastPnl, { sign: true })}</b>
                  {sessionLabel(lastDate)} session
                </span>
              ) : null}
              <span className="fact">
                <b>{usd(overview.total_cash, { compact: true })}</b>
                cash
              </span>
            </p>
          )}
          <NextMove desks={desks} stateById={stateById} obligations={obligations} />
        </div>

      <div className="lanes-chart">
        {n > 2 ? (
          <>
            <svg viewBox={`0 0 ${W} ${H}`} preserveAspectRatio="none" aria-hidden="true">
              <defs>
                <linearGradient id="lanes-fill" x1="0" y1="0" x2="0" y2="1">
                  <stop offset="0" stopColor="var(--signal)" stopOpacity=".26" />
                  <stop offset="1" stopColor="var(--signal)" stopOpacity="0" />
                </linearGradient>
              </defs>
              <line x1="0" x2={W} y1={yOf(100)} y2={yOf(100)} className="base" />
              <path d={`${path(book)} L${xOf(n - 1)} ${H} L0 ${H} Z`} className="area" />
              <path d={path(spy)} className="spy" />
              <path d={path(book)} className="book" />
              <line x1={xOf(n - 1)} x2={xOf(n - 1)} y1="0" y2={H} className="close" />
            </svg>
            <span
              className="lanes-dot"
              style={{ left: `${(xOf(n - 1) / W) * 100}%`, top: `${(yOf(bookEnd) / H) * 100}%` }}
              aria-hidden="true"
            />
            <div className="lanes-legend">
              <span className="book">
                <i /> Book <b className={sgn(bookEnd - 100)}>{pct(bookEnd - 100, { dp: 1 })}</b>
              </span>
              <span className="spy">
                <i /> S&amp;P 500 <b>{pct(spyEnd - 100, { dp: 1 })}</b>
              </span>
              <span className="lanes-note">since {startLabel}, deposits excluded</span>
              <span className="lanes-ranges" role="group" aria-label="Range">
                {RANGES.map((r) => (
                  <button key={r} type="button" aria-pressed={range === r} onClick={() => setRange(r)}>
                    {r === "ALL" ? "All" : r}
                  </button>
                ))}
              </span>
            </div>
          </>
        ) : (
          <p className="lanes-quiet">{digest.error ? "The fleet curve is unavailable." : "Loading the fleet curve…"}</p>
        )}
      </div>
      </div>
    </section>
  );
}

/** The book as a grid of equal tiles, largest holding first: ticker and share
 * of the desk, overall return large, today's move small, and a weight bar
 * along the bottom. Tinted by overall return; a holding near its stop gets a
 * red edge. Nine tiles at most; the last says how many more there are. */
const GRID_MAX = 9;

function BookGrid({ state, equity }: { state: PortfolioState | undefined; equity: number }) {
  const positions = [...(state?.positions ?? [])].sort((a, b) => b.market_value - a.market_value);
  if (!positions.length) return <div className="lane-grid empty">No positions</div>;
  const shown = positions.length > GRID_MAX ? positions.slice(0, GRID_MAX - 1) : positions;
  const rest = positions.length - shown.length;
  return (
    <div className="lane-grid" aria-label="Book">
      {shown.map((p) => {
        const share = equity ? (p.market_value / equity) * 100 : 0;
        const gap = stopDistance(p);
        const day = p.day_change_pct;
        const strength = Math.min(0.9, 0.3 + Math.abs(p.unrealized_pnl_pct) / 9);
        return (
          <span
            key={p.ticker}
            className={`tile ${p.unrealized_pnl >= 0 ? "up" : "down"}${isHot(p) ? " hot" : ""}`}
            style={{ "--a": strength, "--w": `${Math.min(100, share)}%` } as CSSProperties}
            title={[
              `${p.ticker} · ${usd(p.market_value, { compact: true })} (${share.toFixed(1)}% of desk)`,
              `overall ${pct(p.unrealized_pnl_pct, { dp: 1 })}`,
              day != null ? `today ${pct(day, { dp: 1 })}` : null,
              gap !== null ? (gap >= 0 ? `${gap.toFixed(1)}% above stop` : `${Math.abs(gap).toFixed(1)}% below stop`) : null,
            ]
              .filter(Boolean)
              .join(" · ")}
          >
            <span className="t-head">
              <span className="t-name">{p.ticker}</span>
              <small>{share.toFixed(0)}%</small>
            </span>
            <b className="t-total">{pct(p.unrealized_pnl_pct, { dp: 1 })}</b>
            <small className={`t-day ${day != null ? sgn(day) : ""}`}>{day != null ? pct(day, { dp: 1 }) : "—"}</small>
          </span>
        );
      })}
      {rest > 0 && <span className="tile more">+{rest} more</span>}
    </div>
  );
}

function DeskInstrument({
  summary,
  state,
  hue,
  signal,
  review,
  marketOpen,
}: {
  summary: PortfolioSummary;
  state: PortfolioState | undefined;
  hue: string;
  signal: DeskSignal | null;
  review: Obligation | undefined;
  marketOpen: boolean;
}) {
  const series = snapshotSeries(state?.snapshots);
  // The card's backdrop is its own curve: drawn large behind the numbers, so
  // every card looks like its data. The upper third stays clear for the text.
  const W = 300,
    H = 86;
  let curve: { desk: string; area: string } | null = null;
  if (series) {
    const values = series.desk;
    const lo = Math.min(...values),
      hi = Math.max(...values);
    const y = (v: number) => H - 10 - ((v - lo) / (hi - lo || 1)) * (H - 20);
    const x = (i: number) => (i / (series.desk.length - 1)) * W;
    const pts = (s: (number | null)[]) =>
      s.map((v, i) => (v === null ? null : `${x(i).toFixed(1)},${y(v).toFixed(1)}`)).filter(Boolean).join(" ");
    const desk = pts(series.desk);
    curve = { desk, area: `M0,${H} L${desk.split(" ").join(" L")} L${W},${H} Z` };
  }
  const gradientId = `lane-fill-${summary.id.replace(/[^a-z0-9]/gi, "")}`;
  const invested = summary.deployed_pct ?? 0;
  // Today while the market is open; otherwise the last weekday session, the
  // same rule the fleet figure above uses.
  const session = lastSession(state?.snapshots);
  const opened = summary.equity - summary.day_pnl;
  const day = marketOpen
    ? { pnl: summary.day_pnl, pct: opened > 0 ? (summary.day_pnl / opened) * 100 : 0, label: "today" }
    : session
      ? { pnl: session.day_pnl, pct: session.day_pnl_pct, label: `${sessionLabel(session.date)} session` }
      : null;
  const href = to.desk(summary.id);
  const open = (e: MouseEvent<HTMLElement>) => {
    // The whole card opens the desk; links inside it keep their own target,
    // and a drag that selected text is not a click.
    if ((e.target as HTMLElement).closest("a, button") || window.getSelection()?.toString()) return;
    window.location.hash = href;
  };

  return (
    <article
      className={`lane-desk${review ? " asks" : ""}`}
      style={{ "--hue": hue } as CSSProperties}
      onClick={open}
      {...glassPointer(7) /* tilts toward a mouse cursor; inert on touch */}
    >
      {curve && (
        <svg className="lane-backdrop" viewBox={`0 0 ${W} ${H}`} preserveAspectRatio="none" aria-hidden="true">
          <defs>
            <linearGradient id={gradientId} x1="0" y1="0" x2="0" y2="1">
              <stop offset="0" stopColor={hue} stopOpacity=".32" />
              <stop offset="1" stopColor={hue} stopOpacity="0" />
            </linearGradient>
          </defs>
          <path d={curve.area} fill={`url(#${gradientId})`} />
          <polyline points={curve.desk} className="desk" />
        </svg>
      )}
      <header>
        <a className="lane-name" href={href}>
          <i aria-hidden="true" />
          {summary.name}
        </a>
        <span className={`lane-pill ${sgn(summary.total_return_pct)}`} title="All-time return">
          {pct(summary.total_return_pct)}
        </span>
      </header>
      <div className="lane-figures">
        <strong className="lane-equity">{usd(summary.equity)}</strong>
        {day && (
          <span className="lane-day">
            <b className={sgn(day.pnl)}>
              {usd(day.pnl, { sign: true, compact: true })} {pct(day.pct, { dp: 2 })}
            </b>
            {day.label}
          </span>
        )}
      </div>
      <div className="lane-gap" aria-hidden="true" />
      {review ? (
        <a className="lane-ask" href={to.review(summary.id)}>
          Review {review.batch?.total ?? ""} trades
        </a>
      ) : signal && signal.tone !== "review" ? (
        <p className={`lane-signal ${signal.tone}`}>
          <i aria-hidden="true" />
          {signal.text}
        </p>
      ) : null}
      <BookGrid state={state} equity={summary.equity} />
      <p className="lane-book-note">
        <span>
          {summary.num_positions} position{summary.num_positions === 1 ? "" : "s"} · {invested.toFixed(0)}% invested
        </span>
        <span>overall · today</span>
      </p>
    </article>
  );
}

export function HomeLanes({
  overview,
  desks,
  stateById,
  obligations,
  signals,
  marketOpen,
}: {
  overview: OverviewData | undefined;
  desks: PortfolioSummary[];
  stateById: Map<string, PortfolioState>;
  obligations: Obligation[];
  signals: Map<string, DeskSignal | null>;
  marketOpen: boolean;
}) {
  const hueOf = (id: string) => DESK_HUES[Math.max(0, desks.findIndex((d) => d.id === id)) % DESK_HUES.length];
  return (
    <div className="lanes">
      <FleetHero
        overview={overview}
        desks={desks}
        stateById={stateById}
        obligations={obligations}
        marketOpen={marketOpen}
      />
      <section className="lanes-desks" aria-label="Desks">
        {desks.map((summary) => (
          <DeskInstrument
            key={summary.id}
            summary={summary}
            state={stateById.get(summary.id)}
            hue={hueOf(summary.id)}
            signal={signals.get(summary.id) ?? null}
            review={obligations.find((o) => o.kind === "pending_batch" && o.portfolio_id === summary.id)}
            marketOpen={marketOpen}
          />
        ))}
      </section>
    </div>
  );
}
