/** Home as one instrument: the fleet's history drawn large beside its equity
 * and the one thing that needs you, then every desk as a short instrument in a
 * single row that slides when they don't all fit. */
import { useQueries, useQuery } from "@tanstack/react-query";
import { useEffect, useMemo, useRef, useState, type CSSProperties, type MouseEvent, type ReactNode } from "react";
import type { OverviewData, PortfolioState, PortfolioSummary } from "../../lib/types";
import { isHot, stopDistance } from "../lib/derive";
import { pct, sgn, usd } from "../lib/format";
import { crApi } from "../lib/api";
import { useDigest } from "../lib/hooks";
import type { Obligation } from "../lib/types";
import { to } from "../router";
import { glassPointer } from "../lib/glassPointer";
import {
  DESK_HUES,
  lastSession,
  sessionDates,
  allTimeCurve,
  sessionLabel,
  shortDate,
  ytdReturn,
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
  // Today while the market is open, else the last full session; the percent
  // is against the equity the day started with.
  // Year to date: the same histories the desk cards draw (shared cache).
  const histories = useQueries({
    queries: desks.map((d) => ({
      queryKey: ["cr", "equity-curve", d.id],
      queryFn: () => crApi.equityCurve(d.id),
      staleTime: 300_000,
      refetchInterval: 300_000,
    })),
  });
  const yearET = Number(new Intl.DateTimeFormat("en-US", { timeZone: "America/New_York", year: "numeric" }).format(new Date()));
  const ytd = overview ? ytdReturn(histories.map((h) => h.data?.points), yearET, overview.total_return_pct) : null;
  const session = overview
    ? marketOpen
      ? { label: "Today", pnl: overview.total_day_pnl }
      : lastDate
        ? { label: `${sessionLabel(lastDate)} session`, pnl: lastPnl }
        : null
    : null;
  const sessionBase = overview && session ? overview.total_equity - session.pnl : 0;
  const sessionPct = sessionBase > 0 && session ? (session.pnl / sessionBase) * 100 : 0;

  return (
    <section className="lanes-hero" aria-label="Fleet">
      <div className="lanes-hero-top">
        <div className="lanes-total">
          {/* The fleet in three readings, all-time first and largest. */}
          {overview && (
            <div className="lanes-stats">
              <div className="stat lead" aria-label="Net P&L, all time">
                <b className={sgn(overview.total_all_time_pnl)}>{usd(overview.total_all_time_pnl, { sign: true })}</b>
                {ytd !== null && (
                  <em className={sgn(ytd)} title="Since Jan 1, or since MCR began in its first year">
                    {pct(ytd)} YTD
                  </em>
                )}
              </div>
              {session && (
                <div className="stat" aria-label={session.label}>
                  <b className={sgn(session.pnl)}>{usd(session.pnl, { sign: true, compact: true })}</b>
                  <em className={sgn(session.pnl)}>{pct(sessionPct)}</em>
                </div>
              )}
              <div className="stat" aria-label="Cash">
                <b>{usd(overview.total_cash, { compact: true })}</b>
                <em>{overview.total_equity > 0 ? `${((overview.total_cash / overview.total_equity) * 100).toFixed(0)}% of book` : ""}</em>
              </div>
            </div>
          )}
          <NextMove desks={desks} stateById={stateById} obligations={obligations} />
        </div>

      <div className="lanes-chart">
        {n > 2 ? (
          <>
            {/* The plot stops above the legend, so no line runs through it. */}
            <div className="lanes-plot">
            <svg viewBox={`0 0 ${W} ${H}`} preserveAspectRatio="none" aria-hidden="true">
              <defs>
                <linearGradient id="lanes-fill" x1="0" y1="0" x2="0" y2="1">
                  <stop offset="0" stopColor="var(--signal)" stopOpacity=".18" />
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
            </div>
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
 * and today's move in the corner, overall return large beneath (the share
 * of the desk is in the tooltip). Tinted by overall
 * return; a losing holding within 3% of its stop gets a red edge. Two rows of three at most, so the card stays short; the last says how many more there are. */
const GRID_MAX = 6;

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
        // The tile's tint follows the number it shows (overall return, as
        // rounded): +0.0% is neutral, never red. Today's move only colours its text.
        const shown = Math.round(p.unrealized_pnl_pct * 10) / 10;
        const tone = shown > 0 ? "up" : shown < 0 ? "down" : "flat";
        return (
          <span
            key={p.ticker}
            className={`tile ${tone}${isHot(p) ? " hot" : ""}`}
            style={{ "--a": strength } as CSSProperties}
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
              <small className={`t-day ${day != null ? sgn(day) : ""}`} title="Today">
                {day != null ? pct(day, { dp: 1 }) : "—"}
              </small>
            </span>
            <b className="t-total">{pct(p.unrealized_pnl_pct, { dp: 1 })}</b>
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
  // The card's curve is the desk's whole life, in its own band between the
  // figures and the book; nothing is written over it.
  const history = useQuery({
    queryKey: ["cr", "equity-curve", summary.id],
    queryFn: () => crApi.equityCurve(summary.id),
    staleTime: 300_000,
    refetchInterval: 300_000,
  });
  const values = allTimeCurve(history.data?.points);
  const W = 300,
    H = 86;
  let curve: { desk: string; area: string } | null = null;
  if (values) {
    const lo = Math.min(...values),
      hi = Math.max(...values);
    const y = (v: number) => H - 6 - ((v - lo) / (hi - lo || 1)) * (H - 12);
    const x = (i: number) => (i / (values.length - 1)) * W;
    const desk = values.map((v, i) => `${x(i).toFixed(1)},${y(v).toFixed(1)}`).join(" ");
    curve = { desk, area: `M0,${H} L${desk.split(" ").join(" L")} L${W},${H} Z` };
  }
  const firstDay = history.data?.points[0]?.date;
  const gradientId = `lane-fill-${summary.id.replace(/[^a-z0-9]/gi, "")}`;
  const invested = summary.deployed_pct ?? 0;
  // Today while the market is open; otherwise the last weekday session, the
  // same rule the fleet figure above uses (which names the session once).
  const session = lastSession(state?.snapshots);
  const opened = summary.equity - summary.day_pnl;
  const day = marketOpen
    ? { pnl: summary.day_pnl, pct: opened > 0 ? (summary.day_pnl / opened) * 100 : 0 }
    : session
      ? { pnl: session.day_pnl, pct: session.day_pnl_pct }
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
      <header>
        <a className="lane-name" href={href}>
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
          </span>
        )}
      </div>
      <div className="lane-curve" aria-hidden="true">
        {curve ? (
          <svg viewBox={`0 0 ${W} ${H}`} preserveAspectRatio="none">
            <defs>
              <linearGradient id={gradientId} x1="0" y1="0" x2="0" y2="1">
                <stop offset="0" stopColor={hue} stopOpacity=".13" />
                <stop offset="1" stopColor={hue} stopOpacity="0" />
              </linearGradient>
            </defs>
            <path d={curve.area} fill={`url(#${gradientId})`} />
            <polyline points={curve.desk} className="desk" />
          </svg>
        ) : firstDay ? (
          <span>Since {shortDate(firstDay)}</span>
        ) : null}
      </div>
      {review ? (
        <a className="lane-ask" href={to.review(summary.id)}>
          Review {review.batch?.total ?? ""} trades
        </a>
      ) : signal && signal.tone !== "review" ? (
        <p className={`lane-signal ${signal.tone}`}>
          {signal.text}
        </p>
      ) : null}
      <BookGrid state={state} equity={summary.equity} />
      <p className="lane-book-note">
        {summary.num_positions} position{summary.num_positions === 1 ? "" : "s"} · {invested.toFixed(0)}% invested
      </p>
    </article>
  );
}

/** Desks in one row. When they don't all fit, the row slides a page at a
 * time (buttons, trackpad, or shift-wheel) and snaps to whole cards. */
function DeskRail({ children, count }: { children: ReactNode; count: number }) {
  const ref = useRef<HTMLDivElement>(null);
  const [edge, setEdge] = useState({ prev: false, next: false });
  useEffect(() => {
    const el = ref.current;
    if (!el) return;
    const update = () =>
      setEdge({ prev: el.scrollLeft > 2, next: el.scrollLeft + el.clientWidth < el.scrollWidth - 2 });
    update();
    const observer = new ResizeObserver(update);
    observer.observe(el);
    el.addEventListener("scroll", update, { passive: true });
    return () => {
      observer.disconnect();
      el.removeEventListener("scroll", update);
    };
  }, [count]);
  const page = (dir: 1 | -1) => ref.current?.scrollBy({ left: dir * ref.current.clientWidth, behavior: "smooth" });
  return (
    <section
      className={`lanes-desks-wrap${edge.prev ? " can-prev" : ""}${edge.next ? " can-next" : ""}`}
      aria-label="Desks"
    >
      <div ref={ref} className="lanes-desks">
        {children}
      </div>
      {edge.prev && (
        <button type="button" className="rail-step prev" onClick={() => page(-1)} aria-label="Earlier desks">
          <svg viewBox="0 0 16 16" aria-hidden="true"><path d="M10 3 5 8l5 5" /></svg>
        </button>
      )}
      {edge.next && (
        <button type="button" className="rail-step next" onClick={() => page(1)} aria-label="More desks">
          <svg viewBox="0 0 16 16" aria-hidden="true"><path d="m6 3 5 5-5 5" /></svg>
        </button>
      )}
    </section>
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
      <DeskRail count={desks.length}>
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
      </DeskRail>
    </div>
  );
}
