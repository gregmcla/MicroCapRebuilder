/** The four places: Fleet (a menu of Home and the desks), Manage, Operations,
 *  Trade Review. One component so
 *  the desktop top bar and the phone tab bar never drift; targets come from
 *  the route (the desk in focus, its review mode). Manage follows the page:
 *  on Home it is the fleet's bulk management; inside a desk it is that desk's
 *  own controls (analyze, scan, update, manual trades, settings, emergency).
 *  A running bulk job rides along as a beacon to fleet Manage. */
import { useObligations, useOverview } from "../lib/hooks";
import { to, useCrRoute, type AnalysisMode } from "../router";
import { useBulkOperations } from "../fleet/management/useBulkOperations";
import { bulkCounts, bulkLabel } from "../fleet/management/state";
import { useFocusPid } from "./useFocusPid";
import FleetMenu from "./FleetMenu";

export default function MainNav({ className }: { className: string }) {
  const [route] = useCrRoute();
  const focusPid = useFocusPid();
  const { data: overview } = useOverview();
  const { data: obligations } = useObligations();
  const { job } = useBulkOperations();
  const bulk = bulkCounts(job);

  const items = obligations?.items ?? [];
  const openDecisions = items.filter((o) => o.kind === "pending_batch").length;
  const firstActive = (overview?.portfolios ?? []).find((p) => p.status === "active" && !p.exclude_from_aggregates)?.id;
  const pending = items.find((o) => o.kind === "pending_batch" && (!focusPid || o.portfolio_id === focusPid));
  const reviewPid = focusPid ?? pending?.portfolio_id ?? firstActive;
  const pendingMode = pending?.batch?.mode;
  const mode: AnalysisMode =
    route.view === "review" || route.view === "observatory"
      ? route.mode
      : pendingMode === "buys_only" || pendingMode === "sells_only"
        ? pendingMode
        : "full";
  const managing = route.view === "fleet" && route.panel === "manage";
  const deskId = route.view === "desk" ? route.deskId : null;
  const deskName = deskId ? overview?.portfolios?.find((p) => p.id === deskId)?.name ?? deskId : null;
  const deskControls =
    route.view === "desk" && ["commands", "settings", "manual", "emergency"].includes(route.panel ?? "");
  const operating = route.view === "operations";

  return (
    <nav className={className} aria-label="Main">
      <FleetMenu on={(route.view === "fleet" && !managing) || (route.view === "desk" && !deskControls)} />
      {deskId ? (
        <a
          className={deskControls ? "on" : ""}
          href={deskControls ? to.desk(deskId) : to.commands(deskId)}
          title={`${deskName}: analyze, scan, update prices, manual trades, settings, emergency actions`}
        >
          Manage
        </a>
      ) : (
        <a
          className={managing ? "on" : ""}
          href={managing ? to.fleet : to.fleetManage}
          title="Portfolio Management: hire, fork, pause and run desks in bulk"
        >
          Manage
        </a>
      )}
      <a
        className={operating ? "on" : ""}
        href={operating ? to.fleet : to.operations()}
        title="Operations: jobs, runs and the ledger of what the system did"
      >
        Operations
      </a>
      <a className={route.view === "review" ? "on" : ""} href={reviewPid ? to.review(reviewPid, undefined, mode) : to.fleet}>
        Trade Review
        {openDecisions ? (
          <span className="navcount" aria-label={`${openDecisions} pending`}>
            {openDecisions}
          </span>
        ) : null}
      </a>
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
    </nav>
  );
}
