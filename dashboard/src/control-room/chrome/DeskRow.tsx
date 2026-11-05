/** The desktop top row: Home and every desk in rotation with Today, then Trade Review,
 *  Operations and Manage. The way between desks, always visible. The roster comes from
 *  the same list as the phone, never from a remembered count. */

import type { PortfolioSummary } from "../../lib/types";
import { bulkCounts, bulkLabel } from "../fleet/management/state";
import { useBulkOperations } from "../fleet/management/useBulkOperations";
import { pct } from "../lib/format";
import { useObligations, useOverview } from "../lib/hooks";
import { moveTone, sessionFiguresOf } from "../lib/sessionFigures";
import { stripDesks } from "../phone/places";
import { to, useCrRoute, type AnalysisMode } from "../router";
import { useFocusPid } from "./useFocusPid";

function todayPct(d: PortfolioSummary): number {
  return sessionFiguresOf({ session: d.session, equity: d.equity, regular: d.regular_session_pnl ?? d.day_pnl ?? 0, extended: d.extended_hours_pnl ?? 0, status: d.session_status }).regular_pct;
}

export function DeskRowView({
  portfolios,
  activeId,
  home,
  manage,
  operations,
  review,
  reviewHref,
  operationsHref,
  openDecisions,
  beacon,
}: {
  portfolios: PortfolioSummary[];
  activeId: string | null;
  home: boolean;
  manage: boolean;
  operations: boolean;
  review: boolean;
  reviewHref: string;
  operationsHref: string;
  openDecisions: number;
  beacon: { label: string; href: string; running: boolean; failed: boolean } | null;
}) {
  const desks = stripDesks(portfolios);
  return (
    <nav className="deskrow" aria-label="Main">
      <div className="deskrow-desks">
        <a className={`deskb${home ? " on" : ""}`} href={to.fleet} aria-current={home ? "page" : undefined}>
          <span>Home</span>
        </a>
        {desks.map((d) => {
          const on = d.id === activeId;
          const today = todayPct(d);
          return (
            <a key={d.id} className={`deskb${on ? " on" : ""}`} href={to.desk(d.id)} aria-current={on ? "page" : undefined}>
              <span>{d.name}</span>
              <small className={moveTone(today)}>{pct(today)}</small>
            </a>
          );
        })}
      </div>
      <div className="deskrow-places">
        <a className={`placeb${review ? " on" : ""}`} href={reviewHref}>
          Trade Review
          {openDecisions ? (
            <span className="navcount" aria-label={`${openDecisions} pending`}>
              {openDecisions}
            </span>
          ) : null}
        </a>
        <a className={`placeb${operations ? " on" : ""}`} href={operationsHref}>
          Operations
        </a>
        <a className={`placeb${manage ? " on" : ""}`} href={to.fleetManage}>
          Manage
        </a>
        {beacon ? (
          <a className={`bulkbeacon${beacon.running ? " running" : ""}${beacon.failed ? " failed" : ""}`} href={beacon.href} title="Open Portfolio Management">
            {beacon.label}
          </a>
        ) : null}
      </div>
    </nav>
  );
}

export default function DeskRow() {
  const [route] = useCrRoute();
  const focusPid = useFocusPid();
  const { data: overview } = useOverview();
  const { data: obligations } = useObligations();
  const { job } = useBulkOperations();
  const bulk = bulkCounts(job);
  const items = obligations?.items ?? [];
  const portfolios = overview?.portfolios ?? [];
  const firstActive = portfolios.find((p) => p.status === "active" && !p.exclude_from_aggregates)?.id;
  const pending = items.find((o) => o.kind === "pending_batch" && (!focusPid || o.portfolio_id === focusPid));
  const reviewPid = focusPid ?? pending?.portfolio_id ?? firstActive;
  const pendingMode = pending?.batch?.mode;
  const mode: AnalysisMode =
    route.view === "review" || route.view === "observatory" ? route.mode : pendingMode === "buys_only" || pendingMode === "sells_only" ? pendingMode : "full";
  return (
    <DeskRowView
      portfolios={portfolios}
      activeId={focusPid ?? null}
      home={route.view === "fleet" && route.panel !== "manage"}
      manage={route.view === "fleet" && route.panel === "manage"}
      operations={route.view === "operations"}
      review={route.view === "review"}
      reviewHref={reviewPid ? to.review(reviewPid, undefined, mode) : to.fleet}
      operationsHref={to.operations(focusPid ?? undefined)}
      openDecisions={items.filter((o) => o.kind === "pending_batch").length}
      beacon={
        job
          ? {
              label: `${bulkLabel(job.kind)} · ${bulk.done}/${bulk.total}${bulk.failed ? ` · ${bulk.failed} failed` : ""}`,
              href: to.fleetManage,
              running: job.status === "running",
              failed: !!bulk.failed,
            }
          : null
      }
    />
  );
}
