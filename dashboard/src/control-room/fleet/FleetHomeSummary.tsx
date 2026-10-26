/** Home: the fleet drawn as one instrument (equity, next move, the book against
 * the S&P), then each desk as a lit-glass card. The deeper briefing sections
 * keep their own tabs. */
import type { OverviewData, PortfolioState, PortfolioSummary } from "../../lib/types";
import { useDigest } from "../lib/hooks";
import type { DeskStatus } from "../lib/types";
import { to, type FleetBriefingSection } from "../router";
import { FleetBriefingBody } from "./briefing/FleetBriefing";
import { HomeLanes } from "./HomeLanes";
import { useHomeSignals } from "./homeModel";
import "./fleet-home.css";
import "./home-lanes.css";

export default function FleetHomeSummary({
  overview,
  desks,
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
  const marketOpen = overview?.session_status === "regular_hours";
  const { obligations, signals } = useHomeSignals(desks, statusById, stateById);
  const digest = useDigest("3M");
  const tabs: [FleetBriefingSection, string, string][] = [
    ["summary", "Overview", to.fleet],
    ["performance", "Performance", to.fleetBriefing("performance")],
    ["exposure", "Exposure", to.fleetBriefing("exposure")],
    ["learning", "Learning", to.fleetBriefing("learning")],
  ];

  return (
    <main className={`fleet-command-home ${section === "summary" ? "home-v4" : "home-v3"}`} aria-label="Fleet home">
      <header className="home-head">
        <nav className="home-tabs" aria-label="Home sections">
          {tabs.map(([id, label, href]) => (
            <a key={id} href={href} className={section === id ? "on" : ""} aria-current={section === id ? "page" : undefined}>
              {label}
            </a>
          ))}
        </nav>
      </header>
      {section === "summary" ? (
        <HomeLanes
          overview={overview}
          desks={desks}
          stateById={stateById}
          obligations={obligations}
          signals={signals}
          benchOf={(id) => digest.data?.portfolios.find((p) => p.id === id)?.bench_symbol ?? "^GSPC"}
          marketOpen={marketOpen}
        />
      ) : (
        <div className="home-section">
          <FleetBriefingBody section={section} showTabs={false} className="fleet-inline-briefing" />
        </div>
      )}
    </main>
  );
}
