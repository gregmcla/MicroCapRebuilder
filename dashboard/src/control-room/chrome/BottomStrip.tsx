/** Bottom strip — port of b-common.js bottomstrip(). Fleet aggregates cover
 *  active desks only (derived, never a remembered roster). */

import { useObligations, useOverview } from "../lib/hooks";
import { usd } from "../lib/format";
import { sgn } from "../lib/format";
import { to, type AnalysisMode } from "../router";
import { useBulkOperations } from "../fleet/management/useBulkOperations";
import { bulkCounts, bulkLabel } from "../fleet/management/state";

export default function BottomStrip({
  view,
  focusName,
  focusPid,
  authorizePid,
  observatoryPid,
  mode,
}: {
  view: "fleet" | "portfolio" | "analyze" | "approve";
  focusName?: string;
  focusPid?: string | null;
  authorizePid?: string | null;
  observatoryPid?: string | null;
  mode?: AnalysisMode;
}) {
  const { data: overview } = useOverview();
  const { data: obligations } = useObligations();
  const { job } = useBulkOperations();
  const bulk = bulkCounts(job);

  const active = (overview?.portfolios ?? []).filter(
    (p) => p.status === "active" && !p.exclude_from_aggregates,
  );
  const eq = active.reduce((s, p) => s + p.equity, 0);
  const day = active.reduce((s, p) => s + p.day_pnl, 0);
  const cash = active.reduce((s, p) => s + p.cash, 0);
  const posn = active.reduce((s, p) => s + p.num_positions, 0);

  const items = obligations?.items ?? [];
  const openDecisions = items.filter((o) => o.kind === "pending_batch").length;
  const frozen = items
    .filter((o) => o.kind === "frozen_quotes")
    .reduce((s, o) => s + (Number(o.headline.match(/^(\d+)/)?.[1]) || 1), 0);

  const runningTarget = items.find((o) => o.kind === "analysis_running")?.portfolio_id;
  const commandTarget = observatoryPid ?? focusPid ?? active[0]?.id;
  const pendingTarget = items.find(
    (o) => o.kind === "pending_batch" && (!authorizePid || o.portfolio_id === authorizePid),
  );
  const authTarget = authorizePid ?? pendingTarget?.portfolio_id ?? active[0]?.id;
  const pendingMode = pendingTarget?.batch?.mode;
  const authMode: AnalysisMode =
    mode ??
    (pendingMode === "buys_only" || pendingMode === "sells_only" ? pendingMode : "full");

  return (
    <footer className="bottomstrip">
      <div className="bstat">
        <span className="microlabel">Fleet</span>
        <span className="mono">{usd(eq)}</span>
      </div>
      <div className="bstat">
        <span className="microlabel">Day</span>
        <span className={"mono " + sgn(day)}>{usd(day, { sign: true })}</span>
      </div>
      <div className="bstat">
        <span className="microlabel">Cash</span>
        <span className="mono">{usd(cash, { compact: true })}</span>
      </div>
      <div className="bstat">
        <span className="microlabel">Positions</span>
        <span className="mono">{posn}</span>
      </div>
      <div className="bstat">
        <span className="microlabel">Pending reviews</span>
        <span className="mono" style={{ color: openDecisions ? "var(--amber)" : undefined }}>
          {openDecisions ? `${openDecisions} ⚠` : "0"}
        </span>
      </div>
      <div className="bstat">
        <span className="microlabel">Stale prices</span>
        <span className="mono" style={{ color: frozen ? "var(--amber)" : undefined }}>
          {frozen ? `${frozen} ⚠` : "0"}
        </span>
      </div>
      <div className="viewnav">
        {job ? (
          <a
            className={`bulkbeacon${job.status === "running" ? " running" : ""}${bulk.failed ? " failed" : ""}`}
            href={to.fleetManage}
            title="Open Portfolio Management"
          >
            {bulkLabel(job.kind)} · {bulk.done}/{bulk.total}
            {bulk.failed ? ` · ${bulk.failed} failed` : ""}
          </a>
        ) : null}
        {focusName && focusPid ? (
          <a
            className={`focuslabel${view === "portfolio" ? " on" : ""}`}
            href={to.desk(focusPid)}
            title={`Open ${focusName}`}
          >
            <span className="focusprefix">Portfolio: </span>{focusName}
          </a>
        ) : null}
        <a className={view === "fleet" ? "on" : ""} href={to.fleet} title="All portfolios">
          Fleet
        </a>
        <a
          className={view === "analyze" ? "on" : ""}
          href={
            runningTarget
              ? to.observatory(runningTarget, "running")
              : commandTarget
                ? to.commands(commandTarget)
                : to.fleet
          }
        >
          Analyze
        </a>
        <a
          className={view === "approve" ? "on" : ""}
          href={authTarget ? to.review(authTarget, undefined, authMode) : to.fleet}
        >
          Trade Review
          {openDecisions ? (
            <span className="navcount" aria-label={`${openDecisions} pending`}>
              {openDecisions}
            </span>
          ) : null}
        </a>
      </div>
    </footer>
  );
}
