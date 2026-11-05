/** Phone desk page, read top to bottom: value, Today split from after hours, what
 *  waits for you, a sortable holdings table, the PM's latest words, the desk's sparkline,
 *  then its other sections. */

import { useState } from "react";
import type { PortfolioState, PortfolioSummary, Position, SessionFigures } from "../../lib/types";
import { loadSort, nextSort, saveSort, sortRows, type LedgerKey, type LedgerSort } from "../desk/ledgerModel";
import { pct, sgn, usd } from "../lib/format";
import { useDeskState, useJournal, useObligations, useOverview } from "../lib/hooks";
import { extendedLabel, moveTone, sessionFiguresOf, sessionLabel } from "../lib/sessionFigures";
import { heldDays } from "../portfolio/position-inspector/derive";
import { sparkPath } from "../lib/sparkmath";
import type { Obligation } from "../lib/types";
import { to } from "../router";
import { PhoneDay } from "./PhoneHome";
import PhoneTop from "./PhoneTop";
import { firstProse } from "./journalText";

function Th({ k, label, sort, onSort, left }: { k: LedgerKey; label: string; sort: LedgerSort; onSort: (k: LedgerKey) => void; left?: boolean }) {
  const on = sort.key === k;
  return (
    <th className={left ? "left" : undefined} aria-sort={on ? (sort.dir < 0 ? "descending" : "ascending") : "none"}>
      <button type="button" onClick={() => onSort(k)}>
        {label}
        {on ? (sort.dir < 0 ? " ▼" : " ▲") : ""}
      </button>
    </th>
  );
}

export function PhoneHoldingsTable({
  pid,
  positions,
  figures,
  sort,
  onSort,
}: {
  pid: string;
  positions: Position[];
  figures: SessionFigures;
  sort: LedgerSort;
  onSort: (k: LedgerKey) => void;
}) {
  const kind = extendedLabel(figures);
  const shortExt = kind === "Pre-Market" ? "Pre" : "After";
  return (
    <table className="ptab" data-no-swipe>
      <thead>
        <tr>
          <Th k="pos" label="Name" sort={sort} onSort={onSort} left />
          <Th k="val" label="Value" sort={sort} onSort={onSort} />
          <Th k="reg" label={sessionLabel(figures)} sort={sort} onSort={onSort} />
          <Th k="open" label="Open" sort={sort} onSort={onSort} />
          <Th k="stop" label="Stop" sort={sort} onSort={onSort} />
        </tr>
      </thead>
      <tbody>
        {sortRows(positions, sort).map((p) => {
          const held = heldDays(p.entry_date);
          const reg = p.regular_session_change_pct ?? p.day_change_pct;
          const regUsd = p.regular_session_change ?? p.day_change;
          return (
            <tr key={`${p.ticker}:${pid}`} data-k={p.ticker}>
              <td className="left tk">
                <a href={to.position(pid, p.ticker)}>{p.ticker}</a>
                <small>{held == null ? "" : `${held}d`}</small>
              </td>
              <td>{usd(p.market_value, { compact: true })}</td>
              <td className={reg == null ? "" : moveTone(reg)}>
                {reg == null ? "—" : pct(reg)}
                {regUsd == null ? null : <small>{usd(regUsd, { sign: true, compact: true })}</small>}
                {kind && p.extended_hours_change_pct ? (
                  <small className="eh">
                    {shortExt} {pct(p.extended_hours_change_pct)}
                  </small>
                ) : null}
              </td>
              <td className={moveTone(p.unrealized_pnl_pct, 1)}>
                {pct(p.unrealized_pnl_pct, { dp: 1 })}
                <small>{usd(p.unrealized_pnl, { sign: true, compact: true })}</small>
              </td>
              <td className={(p.stop_distance_pct ?? 99) < 3 ? "near" : ""}>{p.stop_distance_pct == null ? "—" : `${p.stop_distance_pct.toFixed(1)}%`}</td>
            </tr>
          );
        })}
      </tbody>
    </table>
  );
}

const SECTIONS = [
  { label: "Journal", path: to.journal },
  { label: "Watchlist", path: to.watchlist },
  { label: "History", path: to.history },
  { label: "Intelligence", path: (id: string) => to.intelligence(id) },
  { label: "Operations", path: (id: string) => to.operations(id) },
  { label: "Settings", path: to.settings },
];

export function PhoneDeskView({
  pid,
  summary,
  state,
  obligations,
  journal,
}: {
  pid: string;
  summary: PortfolioSummary | undefined;
  state: PortfolioState | undefined;
  obligations: Obligation[];
  journal: string | null;
}) {
  const [sort, setSort] = useState<LedgerSort>(loadSort);
  const onSort = (k: LedgerKey) => {
    const next = nextSort(sort, k);
    setSort(next);
    saveSort(next);
  };
  const name = summary?.name ?? pid;
  const positions = state?.positions ?? [];
  const review = obligations.find((o) => o.kind === "pending_batch" && o.portfolio_id === pid);
  const running = obligations.some((o) => o.kind === "analysis_running" && o.portfolio_id === pid);
  const figures = summary
    ? sessionFiguresOf({
        session: state?.session ?? summary.session,
        equity: summary.equity,
        regular: summary.regular_session_pnl ?? summary.day_pnl ?? 0,
        extended: summary.extended_hours_pnl ?? 0,
        status: summary.session_status,
      })
    : null;
  const openPnl = positions.reduce((sum, p) => sum + p.unrealized_pnl, 0);
  const openCost = positions.reduce((sum, p) => sum + p.market_value - p.unrealized_pnl, 0);
  const openPct = openCost > 0 ? (openPnl / openCost) * 100 : 0;
  const prose = journal ? firstProse(journal) : null;
  const spark = summary?.sparkline ?? [];

  return (
    <div className="phone-deskpage">
      <h2 className="phone-deskname">{name}</h2>
      <div className="phone-title mono">{summary ? usd(summary.equity) : "—"}</div>
      {figures ? <PhoneDay figures={figures} label={sessionLabel(figures)} /> : null}
      {summary ? (
        <div className="phone-stats">
          <div>
            <span className="phone-lbl">All-Time</span>
            <b className={`mono ${sgn(summary.total_return_pct)}`}>{pct(summary.total_return_pct)}</b>
            {summary.all_time_pnl != null ? <em className={`mono ${sgn(summary.all_time_pnl)}`}>{usd(summary.all_time_pnl, { sign: true, compact: true })}</em> : null}
          </div>
          <div>
            <span className="phone-lbl">Open P&amp;L</span>
            <b className={`mono ${sgn(openPnl)}`}>{pct(openPct)}</b>
            <em className={`mono ${sgn(openPnl)}`}>{usd(openPnl, { sign: true, compact: true })}</em>
          </div>
          <div>
            <span className="phone-lbl">Cash</span>
            <b className="mono">{usd(summary.cash, { compact: true })}</b>
          </div>
        </div>
      ) : null}

      {running || review ? (
        <div className="phone-needs">
          {running ? (
            <a className="phone-need" href={to.observatory(pid, "running")}>
              <span>
                <b>Analyze is running</b> for {name}.
              </span>
              <i>Watch ›</i>
            </a>
          ) : null}
          {review ? (
            <a className="phone-need" href={to.review(pid)}>
              <span>
                <b>{review.batch?.total ?? "New"} proposed trades</b> are waiting for your review.
              </span>
              <i>Trade Review ›</i>
            </a>
          ) : null}
        </div>
      ) : null}

      <div className="phone-sec">
        <h3>Holdings</h3>
      </div>
      {!positions.length || !figures ? (
        <p className="phone-summary">No holdings.</p>
      ) : (
        <PhoneHoldingsTable pid={pid} positions={positions} figures={figures} sort={sort} onSort={onSort} />
      )}

      {prose ? (
        <>
          <div className="phone-sec">
            <h3>Latest From the PM</h3>
          </div>
          <p className="phone-prose-excerpt">{prose}</p>
          <div className="phone-links">
            <a className="phone-link" href={to.journal(pid)}>
              Read the Journal<i>›</i>
            </a>
          </div>
        </>
      ) : null}

      {spark.length > 1 ? (
        <>
          <div className="phone-sec">
            <h3>Equity</h3>
            <span className="phone-lbl">30 sessions</span>
          </div>
          <div className="phone-chart" data-no-swipe>
            <svg viewBox="0 0 358 80" width="100%" role="img" aria-label={`${name} equity, 30 sessions`}>
              <path d={sparkPath(spark, 358, 80, 4)} fill="none" stroke="var(--signal)" strokeWidth="1.8" />
            </svg>
          </div>
        </>
      ) : null}

      <div className="phone-sec">
        <h3>More in {name}</h3>
      </div>
      <div className="phone-links">
        {SECTIONS.map((s) => (
          <a key={s.label} className="phone-link" href={s.path(pid)}>
            {s.label}
            <i>›</i>
          </a>
        ))}
      </div>
    </div>
  );
}

export default function PhoneDesk({ pid }: { pid: string }) {
  const { data: overview } = useOverview();
  const { data: state } = useDeskState(pid);
  const { data: obligations } = useObligations();
  const { data: journal } = useJournal(pid);
  return (
    <div className="phone-page">
      <PhoneTop />
      <PhoneDeskView
        pid={pid}
        summary={overview?.portfolios.find((p) => p.id === pid)}
        state={state}
        obligations={obligations?.items ?? []}
        journal={typeof journal?.content === "string" ? journal.content : null}
      />
    </div>
  );
}
