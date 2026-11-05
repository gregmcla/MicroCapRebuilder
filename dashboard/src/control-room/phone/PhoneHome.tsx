/** Phone Home: Net P&L, then Today split from after hours, what needs you, and
 *  every desk on two lines so names fit. The book chart sits behind Performance. */

import { useQueries } from "@tanstack/react-query";
import { useMemo, useState } from "react";
import type { OverviewData, PortfolioState, PortfolioSummary, SessionFigures } from "../../lib/types";
import { useFleetHeadline } from "../fleet/useFleetHeadline";
import { PROBLEM_KINDS } from "../fleet/homeModel";
import { crApi } from "../lib/api";
import { extendedLabel, moveTone, sessionFiguresOf, sessionLabel } from "../lib/sessionFigures";
import { pct, sgn, usd } from "../lib/format";
import { useDigest, useObligations, useOverview } from "../lib/hooks";
import type { Obligation } from "../lib/types";
import { to } from "../router";
import { stripDesks } from "./places";
import PhoneTop from "./PhoneTop";

type Range = "3M" | "YTD" | "ALL";
const RANGE_LABEL: Record<Range, string> = { "3M": "3M", YTD: "YTD", ALL: "All" };
const NEAR_STOP = 3;

interface Headline {
  ytd: number | null;
  figures: SessionFigures | null;
}

const signed = (n: number, dp = 1) => (n > 0 ? "+" : n < 0 ? "−" : "") + Math.abs(n).toFixed(dp);

// Book and S&P on one scale (both indexed to 100), plot area 256×120.
const yOn = (v: number, lo: number, hi: number) => 114 - ((v - lo) / (hi - lo || 1)) * 108;
function sharedPath(values: number[], lo: number, hi: number): string {
  return values
    .map((v, i) => `${i ? "L" : "M"}${((i / Math.max(1, values.length - 1)) * 256).toFixed(1)} ${yOn(v, lo, hi).toFixed(1)}`)
    .join(" ");
}

/** Today split from after hours, the phone's large form. */
export function PhoneDay({ figures: f, label }: { figures: SessionFigures; label: string }) {
  const ext = extendedLabel(f);
  return (
    <>
      <div className="pday">
        <span className="l">{label}</span>
        <span className={`a ${moveTone(f.regular_pct)}`}>{pct(f.regular_pct)}</span>
        <span className={`b ${moveTone(f.regular_pct)}`}>{usd(f.regular_pnl, { sign: true })}</span>
      </div>
      {ext ? (
        <div className="pday ext">
          <span className="l">{ext}</span>
          <span className={`a ${moveTone(f.extended_pct)}`}>{pct(f.extended_pct)}</span>
          <span className={`b ${moveTone(f.extended_pct)}`}>{usd(f.extended_pnl, { sign: true })}</span>
        </div>
      ) : null}
    </>
  );
}

export function PhoneHomeView({
  overview,
  desks,
  stateById,
  obligations,
  headline,
  curve,
  range,
  onRange,
}: {
  overview: OverviewData | undefined;
  desks: PortfolioSummary[];
  stateById: Map<string, PortfolioState>;
  obligations: Obligation[];
  headline: Headline;
  curve: { book: number[]; spy: number[] };
  range: Range;
  onRange: (r: Range) => void;
}) {
  const [showChart, setShowChart] = useState(false);
  if (!overview) return <p className="phone-summary">Loading the fleet…</p>;
  const nameOf = (id: string) => desks.find((d) => d.id === id)?.name ?? id;
  const running = obligations.filter((o) => o.kind === "analysis_running");
  const batches = obligations.filter((o) => o.kind === "pending_batch");
  const problems = obligations.filter((o) => PROBLEM_KINDS.includes(o.kind));
  const near = desks
    .flatMap((d) => (stateById.get(d.id)?.positions ?? []).map((p) => ({ desk: d, p })))
    .filter(({ p }) => p.stop_distance_pct != null && p.stop_distance_pct < NEAR_STOP)
    .sort((a, b) => (a.p.stop_distance_pct ?? 0) - (b.p.stop_distance_pct ?? 0));
  const bookEnd = curve.book.at(-1);
  const spyEnd = curve.spy.at(-1);
  const lo = Math.min(...curve.book, ...curve.spy, 100);
  const hi = Math.max(...curve.book, ...curve.spy, 100);

  return (
    <div className="phone-fleet">
      <div className="phone-lbl phone-lbl-lg">Net P&amp;L, All Time</div>
      <div className={`phone-display mono ${sgn(overview.total_all_time_pnl)}`}>{usd(overview.total_all_time_pnl, { sign: true })}</div>
      {headline.figures ? <PhoneDay figures={headline.figures} label={sessionLabel(headline.figures)} /> : null}
      <div className="phone-stats">
        <div>
          <span className="phone-lbl">Year to Date</span>
          <b className={`mono ${headline.ytd === null ? "" : sgn(headline.ytd)}`}>{headline.ytd === null ? "—" : pct(headline.ytd)}</b>
        </div>
        <div>
          <span className="phone-lbl">Book</span>
          <b className="mono">{usd(overview.total_equity, { compact: true })}</b>
        </div>
        <div>
          <span className="phone-lbl">Cash</span>
          <b className="mono">{usd(overview.total_cash, { compact: true })}</b>
        </div>
      </div>

      {running.length || batches.length || near.length || problems.length ? (
        <div className="phone-needs">
          {running.map((o) => (
            <a key={`r-${o.portfolio_id}`} className="phone-need" href={to.observatory(o.portfolio_id, "running")}>
              <span>
                <b>{nameOf(o.portfolio_id)}</b> is analyzing now.
              </span>
              <i>Watch ›</i>
            </a>
          ))}
          {batches.map((o) => (
            <a key={`b-${o.portfolio_id}`} className="phone-need" href={to.review(o.portfolio_id)}>
              <span>
                <b>{nameOf(o.portfolio_id)}</b> has {o.batch?.total ?? "new"} trades waiting for your review.
              </span>
              <i>Trade Review ›</i>
            </a>
          ))}
          {near.length ? (
            <a className="phone-need" href={to.desk(near[0].desk.id)}>
              <span>
                {near.map(({ desk, p }, i) => (
                  <span key={`${p.ticker}:${desk.id}`}>
                    {i ? ", and " : ""}
                    <b className="phone-tk near">{p.ticker}</b> is <span className="phone-near">{p.stop_distance_pct!.toFixed(1)}%</span> from its stop in {desk.name}
                  </span>
                ))}
                .
              </span>
              <i>›</i>
            </a>
          ) : null}
          {problems.map((o) => (
            <a key={`p-${o.kind}-${o.portfolio_id}`} className="phone-need" href={to.desk(o.portfolio_id)}>
              <span>{o.headline}</span>
              <i>›</i>
            </a>
          ))}
        </div>
      ) : null}

      <div className="phone-desks">
        {desks.map((d) => {
          const f = sessionFiguresOf({
            session: d.session,
            equity: d.equity,
            regular: d.regular_session_pnl ?? d.day_pnl ?? 0,
            extended: d.extended_hours_pnl ?? 0,
            status: d.session_status,
          });
          const ext = extendedLabel(f);
          const review = batches.find((o) => o.portfolio_id === d.id);
          const tone = moveTone(f.regular_pct);
          return (
            <a key={d.id} className="pdesk" href={to.desk(d.id)}>
              <span className="n">{d.name}</span>
              <span className={`p ${tone}`}>{pct(f.regular_pct)}</span>
              <span className="vv">
                {usd(d.equity, { compact: true })} <span className="w">All-Time</span>{" "}
                <span className={sgn(d.total_return_pct)}>{pct(d.total_return_pct, { dp: 1 })}</span>
              </span>
              <span className={`d ${tone}`}>{usd(f.regular_pnl, { sign: true })}</span>
              {ext ? (
                <span className="eh">
                  <span className="w">{ext}</span> {pct(f.extended_pct)} {usd(f.extended_pnl, { sign: true })}
                </span>
              ) : null}
              {review ? <b className="rv">{review.batch?.total ?? ""} to review</b> : null}
            </a>
          );
        })}
      </div>

      <div className="phone-links phone-links-tight">
        <button type="button" className="phone-link" aria-expanded={showChart} onClick={() => setShowChart((v) => !v)}>
          Performance<i>{showChart ? "⌄" : "›"}</i>
        </button>
      </div>
      {showChart ? (
        <>
          <div className="phone-sec">
            <h3>Book vs S&amp;P</h3>
            <span className="phone-ranges">
              {(Object.keys(RANGE_LABEL) as Range[]).map((r) => (
                <button key={r} type="button" className={r === range ? "on" : ""} onClick={() => onRange(r)}>
                  {RANGE_LABEL[r]}
                </button>
              ))}
            </span>
          </div>
      {curve.book.length > 1 ? (
        <div className="phone-chart" data-no-swipe>
          <svg viewBox="0 0 358 120" width="100%" role="img" aria-label="Book against the S&P 500">
            <path d={sharedPath(curve.spy, lo, hi)} fill="none" stroke="var(--ink-3)" strokeWidth="1.2" strokeDasharray="3 3" />
            <path d={sharedPath(curve.book, lo, hi)} fill="none" stroke="var(--signal)" strokeWidth="1.8" />
            {bookEnd !== undefined ? (
              <text x="264" y={Math.min(yOn(bookEnd, lo, hi), yOn(spyEnd ?? bookEnd, lo, hi) - 16) + 4} className="phone-chart-lbl strong">
                Book {signed(bookEnd - 100)}
              </text>
            ) : null}
            {spyEnd !== undefined ? (
              <text x="264" y={Math.max(yOn(spyEnd, lo, hi), yOn(bookEnd ?? spyEnd, lo, hi) + 16) + 4} className="phone-chart-lbl">
                S&amp;P {signed(spyEnd - 100)}
              </text>
            ) : null}
          </svg>
        </div>
      ) : null}
        </>
      ) : null}

      <div className="phone-links phone-links-flush">
        <a className="phone-link" href={to.operations()}>
          Fleet Operations<i>›</i>
        </a>
      </div>
    </div>
  );
}

export default function PhoneHome() {
  const { data: overview } = useOverview();
  const { data: obligations } = useObligations();
  const [range, setRange] = useState<Range>("ALL");
  const digest = useDigest(range);
  const desks = useMemo(() => stripDesks(overview?.portfolios ?? []), [overview]);
  const results = useQueries({
    queries: desks.map((d) => ({
      queryKey: ["cr", "state", d.id],
      queryFn: () => crApi.state(d.id),
      refetchInterval: 30000,
      staleTime: 15000,
    })),
  });
  const stateById = useMemo(() => {
    const m = new Map<string, PortfolioState>();
    desks.forEach((d, i) => {
      const st = results[i]?.data;
      if (st) m.set(d.id, st);
    });
    return m;
  }, [desks, results]);
  const headline = useFleetHeadline(overview, desks);
  return (
    <div className="phone-page">
      <PhoneTop />
      <PhoneHomeView
        overview={overview}
        desks={desks}
        stateById={stateById}
        obligations={obligations?.items ?? []}
        headline={headline}
        curve={{ book: digest.data?.book.curve.book ?? [], spy: digest.data?.book.curve.spy ?? [] }}
        range={range}
        onRange={setRange}
      />
    </div>
  );
}
