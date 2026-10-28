/** Fleet home: every active desk, in registry order (spatial memory by
 *  position). Navigation to Manage and Operations lives in the top bar. */

import { useQueries } from "@tanstack/react-query";
import { useMemo } from "react";
import { crApi } from "../lib/api";
import { useOverview, useStatusVector } from "../lib/hooks";
import type { PortfolioState } from "../../lib/types";
import FleetHomeSummary from "./FleetHomeSummary";

export default function FleetView() {
  const { data: overview } = useOverview();
  const { data: vector } = useStatusVector();

  const desks = useMemo(
    () => (overview?.portfolios ?? []).filter((p) => p.status !== "retired" && p.status !== "paused"),
    [overview],
  );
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

  return (
    <section className="fleet-workspace">
      <div className="frame fleet-home-frame">
        <FleetHomeSummary overview={overview} desks={desks} statusById={statusById} stateById={stateById} />
      </div>
    </section>
  );
}
