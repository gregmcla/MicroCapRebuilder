/** Home: the fleet drawn as one instrument (equity over its own curve, and the
 * one thing that needs you), then every desk as a lit-glass card in a single
 * row that slides when they don't all fit. */
import type { OverviewData, PortfolioState, PortfolioSummary } from "../../lib/types";
import type { DeskStatus } from "../lib/types";
import { HomeLanes } from "./HomeLanes";
import { useHomeSignals } from "./homeModel";
import "./home-lanes.css";

export default function FleetHomeSummary({
  overview,
  desks,
  statusById,
  stateById,
}: {
  overview: OverviewData | undefined;
  desks: PortfolioSummary[];
  statusById: Map<string, DeskStatus>;
  stateById: Map<string, PortfolioState>;
}) {
  const marketOpen = overview?.session_status === "regular_hours";
  const { obligations, signals } = useHomeSignals(desks, statusById, stateById);

  return (
    <main className="fleet-command-home home-v4" aria-label="Fleet home">
      <HomeLanes
        overview={overview}
        desks={desks}
        stateById={stateById}
        obligations={obligations}
        signals={signals}
        marketOpen={marketOpen}
      />
    </main>
  );
}
