import { useEffect } from "react";
import DeskFocusView from "../desk/DeskFocusView";
import DockQueue from "../dock/DockQueue";
import { useAllPortfolios, useDeskState, useOverview } from "../lib/hooks";
import {
  to,
  type CrRoute,
} from "../router";
import IntelligenceShell from "../intelligence/IntelligenceShell";
import HistoryView from "./history/HistoryView";
import PositionInspector from "./position-inspector/PositionInspector";
import CandidateInspector from "./watchlist/CandidateInspector";
import WatchlistView from "./watchlist/WatchlistView";
import WorkspaceNav from "./WorkspaceNav";
import PhoneDesk from "../phone/PhoneDesk";
import JournalPane from "../desk/JournalPane";
import { useIsPhone } from "../phone/useIsPhone";
import PortfolioCommands from "../commands/PortfolioCommands";
import ManualTradeFlow from "../commands/ManualTradeFlow";
import EmergencyActions from "../commands/EmergencyActions";
import PortfolioSettings from "../settings/PortfolioSettings";
import TalkPanel from "../talk/TalkPanel";

type DeskRoute = Extract<CrRoute, { view: "desk" }>;

export default function PortfolioWorkspace({ route }: { route: DeskRoute }) {
  const { data: overview } = useOverview();
  const { data: deskState } = useDeskState(route.deskId);
  const deskMeta = overview?.portfolios?.find((portfolio) => portfolio.id === route.deskId);
  const { data: registry } = useAllPortfolios();
  // A paused desk is not in the overview; its name comes from the whole registry.
  const name = deskMeta?.name ?? registry?.portfolios.find((portfolio) => portfolio.id === route.deskId)?.name ?? route.deskId;
  const baseHref = to.workspace(route.deskId, route.workspace);
  const intelligenceSection = route.intelligenceSection ?? "snapshot";
  const phone = useIsPhone();

  useEffect(() => {
    const onKey = (event: KeyboardEvent) => {
      const target = event.target as HTMLElement | null;
      if (
        target &&
        (target.tagName === "INPUT" ||
          target.tagName === "TEXTAREA" ||
          target.tagName === "SELECT" ||
          target.isContentEditable)
      ) {
        return;
      }
      const key = event.key.toLowerCase();
      if (key === "j") {
        event.preventDefault();
        window.location.hash = to.journal(route.deskId).slice(1);
      } else if (key === "i") {
        event.preventDefault();
        window.location.hash = to.intelligence(route.deskId).slice(1);
      } else if (key === "o") {
        event.preventDefault();
        window.location.hash = to.operations(route.deskId).slice(1);
      } else if (event.key === "/") {
        event.preventDefault();
        window.location.hash = to.commands(route.deskId).slice(1);
      } else if (event.key === "Escape" && route.panel === "journal") {
        event.preventDefault();
        window.location.hash = to.desk(route.deskId).slice(1);
      } else if (event.key === "Escape" && !route.panel && !route.position) {
        event.preventDefault();
        window.location.hash =
          route.workspace === "positions" ? to.fleet.slice(1) : to.desk(route.deskId).slice(1);
      }
    };
    document.addEventListener("keydown", onKey);
    return () => document.removeEventListener("keydown", onKey);
  }, [route.deskId, route.panel, route.position, route.workspace]);

  return (
    <section className="portfolio-workspace">
      <WorkspaceNav
        portfolioId={route.deskId}
        workspace={route.workspace}
        panel={route.panel}
      />
      <div className="workspace-body">
        {route.workspace === "positions" && phone && route.panel === "journal" ? (
          <div className="phone-page">
            <JournalPane deskId={route.deskId} deskName={name} versionKey={route.journalVersion} phone />
          </div>
        ) : route.workspace === "positions" && phone ? (
          <PhoneDesk pid={route.deskId} />
        ) : route.workspace === "positions" ? (
          <DeskFocusView
            deskId={route.deskId}
            journal={route.panel === "journal"}
            keyboardNavigation={false}
            selectedTicker={route.position}
            journalVersion={route.journalVersion}
          />
        ) : route.workspace === "watchlist" ? (
          <div className="frame">
            <WatchlistView pid={route.deskId} />
            <DockQueue defaultCollapsed />
          </div>
        ) : (
          <div className="frame">
            <HistoryView pid={route.deskId} />
            <DockQueue defaultCollapsed />
          </div>
        )}

        {route.panel === "intelligence" ? (
          <IntelligenceShell
            pid={route.deskId}
            portfolioName={name}
            section={intelligenceSection}
            ticker={route.intelligenceTicker}
            trace={route.intelligenceTrace}
            backHref={baseHref}
            phone={phone}
          />
        ) : null}

        {route.panel === "commands" ? (
          <PortfolioCommands pid={route.deskId} portfolioName={name} />
        ) : null}

        {route.panel === "manual" ? (
          <ManualTradeFlow
            key={`${route.deskId}:${route.manualSide ?? "buy"}:${route.manualTicker ?? ""}`}
            pid={route.deskId}
            portfolioName={name}
            initialSide={route.manualSide ?? "buy"}
            initialTicker={route.manualTicker}
          />
        ) : null}

        {route.panel === "settings" ? (
          <PortfolioSettings pid={route.deskId} portfolioName={name} universe={deskMeta?.universe} />
        ) : null}

        {route.panel === "emergency" ? (
          <EmergencyActions pid={route.deskId} portfolioName={name} />
        ) : null}

        {route.panel === "talk" && !phone ? (
          <TalkPanel key={route.deskId} pid={route.deskId} name={name} />
        ) : null}

        {!route.panel && route.position && (route.workspace !== "watchlist" || deskState) ? (
          route.workspace === "watchlist" &&
          !deskState?.positions.some(
            (position) => position.ticker.toUpperCase() === route.position?.toUpperCase(),
          ) ? (
            <CandidateInspector
              key={`${route.deskId}:${route.position}:candidate`}
              pid={route.deskId}
              ticker={route.position}
            />
          ) : (
            <PositionInspector
              key={`${route.deskId}:${route.position}:${route.workspace}`}
              pid={route.deskId}
              ticker={route.position}
              workspace={route.workspace}
            />
          )
        ) : null}
      </div>
    </section>
  );
}
