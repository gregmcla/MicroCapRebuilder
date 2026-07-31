/** Fleet Control Room — 8 desk instruments in fixed positions + Decision Dock.
 *  Desk order comes from the registry (spatial memory by position). */

import { useQueries } from "@tanstack/react-query";
import { useMemo } from "react";
import { crApi } from "../lib/api";
import { useOverview, useStatusVector } from "../lib/hooks";
import { deskCodes } from "../lib/derive";
import DockQueue from "../dock/DockQueue";
import type { PortfolioState } from "../../lib/types";
import { to, type FleetBriefingSection, type FleetPanel } from "../router";
import FleetHomeSummary from "./FleetHomeSummary";

export default function FleetView({
  activePanel = null,
  section = "summary",
}: {
  activePanel?: FleetPanel | null;
  section?: FleetBriefingSection;
}) {
  const { data: overview } = useOverview();
  const { data: vector } = useStatusVector();

  const desks = useMemo(
    () => (overview?.portfolios ?? []).filter((p) => p.status !== "retired" && p.status !== "paused"),
    [overview],
  );
  const codes = useMemo(() => deskCodes(desks.map((d) => d.id)), [desks]);
  const statusById = useMemo(() => {
    const m = new Map((vector?.desks ?? []).map((d) => [d.portfolio_id, d]));
    return m;
  }, [vector]);

  const stateResults = useQueries({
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
      const st = stateResults[i]?.data;
      if (st) m.set(d.id, st);
    });
    return m;
  }, [desks, stateResults]);

  const primaryBatchPid =
    (vector?.desks ?? []).find((d) => d.pulse)?.portfolio_id ?? null;
  return (
    <section className="fleet-workspace">
      <nav className="workspace-nav fleet-tools" aria-label="Fleet tools">
        <span className="microlabel workspace-label">All portfolios</span>
        <div className="workspace-links">
          <a className={!activePanel ? "on" : ""} href={to.fleet} aria-current={!activePanel ? "page" : undefined}>
            Fleet
          </a>
        </div>
        <div className="workspace-tools">
          <a
            className={activePanel === "briefing" ? "on" : ""}
            href={to.fleetBriefing()}
            aria-current={activePanel === "briefing" ? "page" : undefined}
          >
            Briefing
          </a>
          <a
            className={activePanel === "manage" ? "on" : ""}
            href={to.fleetManage}
            aria-current={activePanel === "manage" ? "page" : undefined}
          >
            Portfolio Management
          </a>
          <a href={to.operations()}>Operations</a>
        </div>
      </nav>
      <div className="frame fleet-home-frame">
        <FleetHomeSummary
          overview={overview}
          desks={desks}
          codes={codes}
          statusById={statusById}
          stateById={stateById}
          section={section}
        />
        <DockQueue selectedPid={primaryBatchPid} defaultCollapsed />
      </div>
    </section>
  );
}
