/** Phone desk page, read top to bottom: the desk's value in four lines, what
 *  waits for you, holdings nearest-stop first on one shared stop-to-target
 *  scale, the PM's latest words, then the desk's other sections. */

import { useState } from "react";
import type { PortfolioState, PortfolioSummary, Position } from "../../lib/types";
import { lastSession, sessionLabel, sessionMove } from "../fleet/homeModel";
import { pct, sgn, usd } from "../lib/format";
import { useDeskState, useJournal, useObligations, useOperatorPlan, useOverview } from "../lib/hooks";
import { PHONE_PLAN_LINE } from "../talk/planStatus";
import { heldDays } from "../portfolio/position-inspector/derive";
import { sparkPath } from "../lib/sparkmath";
import type { Obligation } from "../lib/types";
import { to } from "../router";
import PhoneTop from "./PhoneTop";
import RangeBar from "./RangeBar";
import { holdingRange, isNear } from "./rangeMath";
import { firstProse } from "./journalText";


function HoldingRow({ p, pid }: { p: Position; pid: string }) {
  const r = holdingRange(p);
  return (
    <a className="phone-holding" href={to.position(pid, p.ticker)}>
      <span className="phone-h1 mono">
        <span className={`phone-tk${isNear(r.stopPct) ? " near" : ""}`}>{p.ticker}</span>
        <span>{usd(p.market_value, { compact: true })}</span>
        <span className={sgn(p.unrealized_pnl_pct)}>{pct(p.unrealized_pnl_pct, { dp: 1 })}</span>
      </span>
      <RangeBar stopPct={r.stopPct} targetPct={r.targetPct} entryPct={r.entryPct} trailing={`${heldDays(p.entry_date) ?? "—"}d`} />
    </a>
  );
}

function HoldingsTable({ positions }: { positions: Position[] }) {
  return (
    <table className="phone-table mono" data-no-swipe>
      <thead>
        <tr>
          <th>Pos</th>
          <th>Value</th>
          <th>P&amp;L</th>
          <th>Stop</th>
          <th>Held</th>
        </tr>
      </thead>
      <tbody>
        {positions.map((p) => (
          <tr key={p.ticker}>
            <td>{p.ticker}</td>
            <td>{usd(p.market_value, { compact: true })}</td>
            <td className={sgn(p.unrealized_pnl_pct)}>{pct(p.unrealized_pnl_pct, { dp: 1 })}</td>
            <td>{p.stop_distance_pct != null ? `−${p.stop_distance_pct.toFixed(1)}` : ""}</td>
            <td>{heldDays(p.entry_date) ?? "—"}d</td>
          </tr>
        ))}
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
  marketOpen,
  planWaiting = false,
}: {
  pid: string;
  summary: PortfolioSummary | undefined;
  state: PortfolioState | undefined;
  obligations: Obligation[];
  journal: string | null;
  marketOpen: boolean;
  /** Talk First: a plan is waiting for this desk's next Analyze. */
  planWaiting?: boolean;
}) {
  const [table, setTable] = useState(false);
  const name = summary?.name ?? pid;
  const positions = [...(state?.positions ?? [])].sort((a, b) => (a.stop_distance_pct ?? 99) - (b.stop_distance_pct ?? 99));
  const review = obligations.find((o) => o.kind === "pending_batch" && o.portfolio_id === pid);
  const running = obligations.some((o) => o.kind === "analysis_running" && o.portfolio_id === pid);
  const last = lastSession(state?.snapshots);
  const move = marketOpen ? { label: "today", pnl: summary?.day_pnl ?? 0 } : last ? { label: `${sessionLabel(last.date)} session`, pnl: sessionMove(last).pnl } : null;
  const spx = state?.spx_return_pct;
  const prose = journal ? firstProse(journal) : null;
  const spark = summary?.sparkline ?? [];

  return (
    <div className="phone-deskpage">
      <h2 className="phone-deskname">{name}</h2>
      <div className="phone-title mono">{summary ? usd(summary.equity) : "—"}</div>
      {summary ? (
        <p className="phone-summary mono">
          {move && move.pnl !== 0 ? <span className={sgn(move.pnl)}>{usd(move.pnl, { sign: true, compact: true })} {move.label} · </span> : null}
          <span className={sgn(summary.total_return_pct)}>{pct(summary.total_return_pct)}</span> since start
          {spx != null ? ` · S&P ${pct(spx)}` : ""} · cash {usd(summary.cash, { compact: true })}
        </p>
      ) : null}

      {running || review || planWaiting ? (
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
          {planWaiting ? (
            <div className="phone-need">
              <span>{PHONE_PLAN_LINE}</span>
            </div>
          ) : null}
        </div>
      ) : null}

      <div className="phone-sec">
        <h3>Holdings</h3>
        <button type="button" className="phone-textlink" onClick={() => setTable((t) => !t)}>
          {table ? "Rows" : "Table"}
        </button>
      </div>
      {!positions.length ? (
        <p className="phone-summary">No holdings.</p>
      ) : table ? (
        <HoldingsTable positions={positions} />
      ) : (
        <>
          <div className="phone-hcols">
            <span>Nearest stop first</span>
            <span>Value</span>
            <span>Return</span>
          </div>
          <div className="phone-holdings">
            {positions.map((p) => (
              <HoldingRow key={`${p.ticker}:${pid}`} p={p} pid={pid} />
            ))}
          </div>
        </>
      )}

      {prose ? (
        <>
          <div className="phone-sec">
            <h3>Latest from the PM</h3>
          </div>
          <p className="phone-prose-excerpt">{prose}</p>
          <div className="phone-links">
            <a className="phone-link" href={to.journal(pid)}>
              Read the journal<i>›</i>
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
  const { data: plan } = useOperatorPlan(pid);
  return (
    <div className="phone-page">
      <PhoneTop />
      <PhoneDeskView
        pid={pid}
        summary={overview?.portfolios.find((p) => p.id === pid)}
        state={state}
        obligations={obligations?.items ?? []}
        journal={typeof journal?.content === "string" ? journal.content : null}
        marketOpen={overview?.session_status === "regular_hours"}
        planWaiting={!!plan?.active}
      />
    </div>
  );
}
