import { useMemo, useState } from "react";
import type { OverviewData, PortfolioState, PortfolioSummary } from "../../lib/types";
import { deskCalc, isHot, seriesReturn } from "../lib/derive";
import { pct, sgn, usd } from "../lib/format";
import { useDigest } from "../lib/hooks";
import { Spark } from "../lib/spark";
import type { DeskStatus } from "../lib/types";
import { to, type FleetBriefingSection } from "../router";
import { ViewSwitcher, type CollectionView } from "../chrome/ViewSwitcher";
import { FleetBriefingBody, FleetCurve, RangeControl } from "./briefing/FleetBriefing";
import { fleetBookFacts, type BriefingRange } from "./briefing/derive";

function chartDates(range: BriefingRange): string[] {
  if (range === "ALL") return ["START", "MID", "NOW"];
  const now = new Date();
  const days = range === "1W" ? [-7, -3, 0] : range === "1M" ? [-30, -15, 0] : range === "3M" ? [-90, -60, -30, 0] : [];
  if (range === "YTD") {
    return [
      new Date(now.getFullYear(), 0, 2),
      new Date(now.getFullYear(), 3, 1),
      new Date(now.getFullYear(), 6, 1),
      now,
    ].map((date) => date.toLocaleDateString("en-US", { month: "short", day: "numeric" }).toUpperCase());
  }
  return days.map((offset) => {
    const date = new Date(now);
    date.setDate(date.getDate() + offset);
    return date.toLocaleDateString("en-US", { month: "short", day: "numeric" }).toUpperCase();
  });
}

function LedgerAlert({ status, nearStop }: { status: DeskStatus | undefined; nearStop: number }) {
  const exception = status?.exceptions.find((item) => !item.info);
  let label: string | null = null;
  if (nearStop > 0) label = `${nearStop} near stop`;
  else if (exception?.code === "FROZEN_QUOTES") label = "stale prices";
  else if (exception?.code === "OVER_CAP") label = "over cap";
  else if (exception) label = exception.text;
  if (!label) return <span className="fleet-ledger-clear">—</span>;
  return (
    <span className="fleet-ledger-alert" title={exception?.text}>
      <i aria-hidden="true" />
      {label}
    </span>
  );
}

function LedgerRow({
  summary,
  state,
  status,
  code,
}: {
  summary: PortfolioSummary;
  state: PortfolioState | undefined;
  status: DeskStatus | undefined;
  code: string;
}) {
  const base = summary.equity - summary.day_pnl;
  const dayPct = base ? (summary.day_pnl / base) * 100 : 0;
  const calc = state ? deskCalc(state) : null;
  const path = calc?.s30 ?? (summary.equity_curve ?? []).slice(-22);
  const trend = calc?.trend30 ?? (path.length > 2 ? seriesReturn(path) : 0);
  const deployed = summary.deployed_pct ?? calc?.deployPct ?? 0;
  const nearStop = state ? state.positions.filter(isHot).length : 0;

  return (
    <a className="fleet-ledger-row" href={to.desk(summary.id)} aria-label={`Open ${summary.name}`}>
      <span className="fleet-ledger-name">
        <i>{code}</i>
        <b>{summary.name}</b>
        <small><LedgerAlert status={status} nearStop={nearStop} /></small>
      </span>
      <span className="fleet-ledger-equity mono">{usd(summary.equity)}</span>
      <span className={`fleet-ledger-day mono ${sgn(summary.day_pnl)}`}>
        <b>{usd(summary.day_pnl, { sign: true })}</b>
        <small>{pct(dayPct)}</small>
      </span>
      <span className="fleet-ledger-trend">
        {path.length > 2 ? (
          <Spark values={path} w={60} h={26} cls={`fleet-ledger-spark ${sgn(trend)}`} />
        ) : (
          <span className="fleet-ledger-no-history">—</span>
        )}
      </span>
      <span className="fleet-ledger-deployed mono">{deployed.toFixed(0)}%</span>
      <span className="fleet-ledger-alert-cell"><LedgerAlert status={status} nearStop={nearStop} /></span>
      <span className="fleet-ledger-status">
        <b className="mono">{deployed.toFixed(0)}%</b>
        <LedgerAlert status={status} nearStop={nearStop} />
      </span>
    </a>
  );
}

function PortfolioCard({
  summary,
  state,
  status,
  code,
}: {
  summary: PortfolioSummary;
  state: PortfolioState | undefined;
  status: DeskStatus | undefined;
  code: string;
}) {
  const base = summary.equity - summary.day_pnl;
  const dayPct = base ? (summary.day_pnl / base) * 100 : 0;
  const calc = state ? deskCalc(state) : null;
  const path = calc?.s30 ?? (summary.equity_curve ?? []).slice(-22);
  const trend = calc?.trend30 ?? (path.length > 2 ? seriesReturn(path) : 0);
  const deployed = summary.deployed_pct ?? calc?.deployPct ?? 0;
  const nearStop = state ? state.positions.filter(isHot).length : 0;
  const hasAlert = nearStop > 0 || status?.exceptions.some((item) => !item.info);
  const lifetimeReturn = Number.isFinite(summary.total_return_pct) ? summary.total_return_pct : 0;
  const lifetimePnl = Number.isFinite(summary.all_time_pnl) ? summary.all_time_pnl : 0;
  const returnTone = sgn(lifetimeReturn);

  return (
    <a
      className={`fleet-portfolio-card return-${returnTone}${hasAlert ? " attention" : ""}`}
      href={to.desk(summary.id)}
      aria-label={`Open ${summary.name}, all-time return ${pct(lifetimeReturn)}`}
    >
      <span className="fleet-card-watermark mono" aria-hidden="true">{code.replace("D-", "")}</span>
      <header>
        <span className="fleet-card-identity">
          <i>{code}</i>
          <b>{summary.name}</b>
        </span>
        <span className={`fleet-card-state ${hasAlert ? "warn" : "nominal"}`}>
          {hasAlert ? "ATTENTION" : summary.status === "incubating" ? "INCUBATING" : "NOMINAL"}
        </span>
      </header>
      <div className="fleet-card-performance">
        <span className="fleet-card-equity">
          <small>Equity</small>
          <strong className="mono">{usd(summary.equity)}</strong>
        </span>
        <span
          className={`fleet-card-return mono ${returnTone}`}
          data-testid="portfolio-all-time-return"
          title={`${usd(lifetimePnl, { sign: true })} all-time P&L`}
        >
          <small><i aria-hidden="true" />All-time return</small>
          <strong>{pct(lifetimeReturn)}</strong>
          <em>{usd(lifetimePnl, { compact: true, sign: true })} P&amp;L</em>
        </span>
      </div>
      <div className="fleet-card-curve">
        <div className="fleet-card-curve-meta">
          <span className="microlabel"><i aria-hidden="true" /> 30D signal</span>
          <span className={`fleet-card-day mono ${sgn(summary.day_pnl)}`}>
            <small>Today</small>
            <b>{usd(summary.day_pnl, { sign: true })}</b>
            <em>{pct(dayPct)}</em>
          </span>
          <b className={`fleet-card-trend mono ${sgn(trend)}`}>{path.length > 2 ? pct(trend, { dp: 1 }) : "—"}</b>
        </div>
        {path.length > 2 ? (
          <Spark values={path} w={220} h={42} cls={`fleet-ledger-spark ${sgn(trend)}`} />
        ) : (
          <span className="fleet-ledger-no-history mono">AWAITING HISTORY</span>
        )}
      </div>
      <dl className="fleet-card-facts">
        <div><dt>Deployed</dt><dd className="mono">{deployed.toFixed(0)}%</dd></div>
        <div><dt>Cash</dt><dd className="mono">{usd(summary.cash, { compact: true })}</dd></div>
        <div><dt>Positions</dt><dd className="mono">{summary.num_positions}</dd></div>
      </dl>
      <footer>
        <LedgerAlert status={status} nearStop={nearStop} />
        <span>Open portfolio →</span>
      </footer>
    </a>
  );
}

function FleetFacts({ overview }: { overview: OverviewData | undefined }) {
  const facts = fleetBookFacts(overview);
  const rows = facts ? [
    { label: "Total equity", value: usd(facts.equity) },
    { label: "Starting capital", value: usd(facts.startingCapital) },
    { label: "All-time P&L", value: usd(facts.allTimePnl, { sign: true }), sign: sgn(facts.allTimePnl) },
    { label: "Return", value: pct(facts.returnPct), sign: sgn(facts.returnPct) },
    { label: "Cash", value: usd(facts.cash) },
    { label: "Positions / active", value: `${facts.positions} / ${facts.activePortfolios}` },
  ] : [];

  return (
    <dl className={`fleet-home-facts${facts ? "" : " loading"}`} aria-label="Fleet totals">
      {rows.map((row) => (
        <div key={row.label}>
          <dt>{row.label}</dt>
          <dd className={`mono${row.sign ? ` ${row.sign}` : ""}`}>{row.value}</dd>
        </div>
      ))}
    </dl>
  );
}

function FleetSummaryPanel({
  overview,
  desks,
  codes,
  statusById,
  stateById,
}: {
  overview: OverviewData | undefined;
  desks: PortfolioSummary[];
  codes: Record<string, string>;
  statusById: Map<string, DeskStatus>;
  stateById: Map<string, PortfolioState>;
}) {
  const [range, setRange] = useState<BriefingRange>("3M");
  const [portfolioView, setPortfolioView] = useState<CollectionView>("cards");
  const digest = useDigest(range);
  const deskColumns = useMemo(
    () => [desks.slice(0, 4), desks.slice(4, 8)],
    [desks],
  );

  return (
    <>
      <div className="fleet-summary-chart">
        <RangeControl value={range} onChange={setRange} />
        {digest.error ? (
          <div className="fleet-home-source-error">FLEET CURVE UNAVAILABLE</div>
        ) : digest.data ? (
          <FleetCurve
            book={digest.data.book.curve.book}
            spy={digest.data.book.curve.spy}
            range={digest.data.book.curve.range}
            compact
            axisLabels={chartDates(range)}
          />
        ) : (
          <div className="fleet-home-curve-loading">LOADING VERIFIED FLEET HISTORY…</div>
        )}
      </div>

      <section className="fleet-ledger" aria-labelledby="portfolio-ledger-title">
        <header>
          <h2 id="portfolio-ledger-title">Portfolio {portfolioView === "ledger" ? "Ledger" : "Cards"}</h2>
          <ViewSwitcher value={portfolioView} onChange={setPortfolioView} label="Portfolio display" />
          <span className="mono">{desks.length} PORTFOLIOS</span>
        </header>
        {portfolioView === "ledger" ? (
          <div className="fleet-ledger-grid">
            {deskColumns.map((column, columnIndex) => (
              <div className="fleet-ledger-column" key={columnIndex}>
                <div className="fleet-ledger-head" aria-hidden="true">
                  <span>Portfolio</span><span>Equity</span><span>Today</span><span>30D</span><span>Deployed</span><span>Alerts</span><span className="fleet-ledger-status-head">Status</span>
                </div>
                {column.map((summary) => (
                  <LedgerRow
                    key={summary.id}
                    summary={summary}
                    state={stateById.get(summary.id)}
                    status={statusById.get(summary.id)}
                    code={codes[summary.id]}
                  />
                ))}
              </div>
            ))}
            {desks.length === 0 ? (
              <div className="fleet-ledger-empty">{overview ? "NO PORTFOLIOS IN ROTATION" : "LOADING THE FLEET…"}</div>
            ) : null}
          </div>
        ) : (
          <div className="fleet-card-grid">
            {desks.map((summary) => (
              <PortfolioCard
                key={summary.id}
                summary={summary}
                state={stateById.get(summary.id)}
                status={statusById.get(summary.id)}
                code={codes[summary.id]}
              />
            ))}
            {desks.length === 0 ? (
              <div className="fleet-ledger-empty">{overview ? "NO PORTFOLIOS IN ROTATION" : "LOADING THE FLEET…"}</div>
            ) : null}
          </div>
        )}
      </section>
    </>
  );
}

export default function FleetHomeSummary({
  overview,
  desks,
  codes,
  statusById,
  stateById,
  section,
}: {
  overview: OverviewData | undefined;
  desks: PortfolioSummary[];
  codes: Record<string, string>;
  statusById: Map<string, DeskStatus>;
  stateById: Map<string, PortfolioState>;
  section: FleetBriefingSection;
}) {
  return (
    <main className="fleet-command-home" aria-label="Fleet briefing and portfolio ledger">
      <section className="fleet-briefing-hero" aria-labelledby="fleet-briefing-title">
        <header>
          <div>
            <span className="microlabel">Supervisory layer</span>
            <h1 id="fleet-briefing-title">Fleet Briefing</h1>
          </div>
          <span className="fleet-verified-state"><i aria-hidden="true" /> VERIFIED LEDGER STATE</span>
        </header>
        <FleetFacts overview={overview} />
        <nav className="fleet-briefing-tabs" aria-label="Fleet briefing section">
          <a className={section === "summary" ? "on" : ""} href={to.fleet} aria-current={section === "summary" ? "page" : undefined}>Summary</a>
          <a className={section === "performance" ? "on" : ""} href={to.fleetBriefing("performance")} aria-current={section === "performance" ? "page" : undefined}>Performance</a>
          <a className={section === "exposure" ? "on" : ""} href={to.fleetBriefing("exposure")} aria-current={section === "exposure" ? "page" : undefined}>Exposure</a>
          <a className={section === "learning" ? "on" : ""} href={to.fleetBriefing("learning")} aria-current={section === "learning" ? "page" : undefined}>Learning</a>
        </nav>
        {section !== "summary" ? (
          <FleetBriefingBody section={section} showTabs={false} className="fleet-inline-briefing" />
        ) : null}
      </section>
      {section === "summary" ? (
        <FleetSummaryPanel
          overview={overview}
          desks={desks}
          codes={codes}
          statusById={statusById}
          stateById={stateById}
        />
      ) : null}
    </main>
  );
}
