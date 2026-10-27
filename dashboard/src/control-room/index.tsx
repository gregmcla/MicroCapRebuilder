/** Control Room — MCR's production operator shell. */

import { Component, useEffect, type ReactNode } from "react";
import "./control-room.css";
import {
  useCrRoute,
  type CrRoute,
} from "./router";
import Topbar from "./chrome/Topbar";
import BottomStrip from "./chrome/BottomStrip";
import FleetView from "./fleet/FleetView";
import ReviewView from "./review/ReviewView";
import ObservatoryView from "./observatory/ObservatoryView";
import { useOverview } from "./lib/hooks";
import PortfolioWorkspace from "./portfolio/PortfolioWorkspace";
import ParityHarness from "./parity/ParityHarness";
import PortfolioManagement from "./fleet/management/PortfolioManagement";
import { BulkOperationsProvider } from "./fleet/management/BulkOperationsContext";
import OperationsLedger from "./operations/OperationsLedger";
// Last, so the phone layout overrides every component sheet imported above.
import "./phone.css";

// Local dev sandbox (dev/run_sandbox.sh): real fleet view plus a fixed badge.
const SANDBOX = import.meta.env.VITE_MCR_SANDBOX === "1";

interface EBState {
  error: Error | null;
}
/** Same contract as the classic App ErrorBoundary: render crashes recover, never blank. */
class CrErrorBoundary extends Component<{ children: ReactNode }, EBState> {
  state: EBState = { error: null };
  static getDerivedStateFromError(error: Error): EBState {
    return { error };
  }
  componentDidCatch(error: Error, info: { componentStack: string }) {
    console.error("[ControlRoom ErrorBoundary] render crash:", error, info.componentStack);
  }
  render() {
    const { error } = this.state;
    if (!error) return this.props.children;
    return (
      <div
        style={{
          flex: 1,
          display: "flex",
          flexDirection: "column",
          alignItems: "center",
          justifyContent: "center",
          gap: 10,
          padding: 40,
        }}
      >
        <p style={{ fontSize: 13, fontWeight: 600, color: "var(--red)" }}>Render error</p>
        <p style={{ fontSize: 11.5, color: "var(--ink-2)", maxWidth: 480, textAlign: "center" }}>
          {error.message}
        </p>
        <button
          onClick={() => this.setState({ error: null })}
          style={{
            fontSize: 11,
            padding: "6px 16px",
            borderRadius: 3,
            border: "1px solid var(--line-2)",
            color: "var(--ink-2)",
          }}
        >
          Try again
        </button>
      </div>
    );
  }
}

type FleetRoute = Extract<CrRoute, { view: "fleet" }>;

function FleetRouteView({ route }: { route: FleetRoute }) {
  const section = route.section ?? "summary";
  return (
    <div className="surface-host">
      <FleetView activePanel={route.panel} section={section} />
      {route.panel === "manage" ? <PortfolioManagement /> : null}
    </div>
  );
}

function OperationsRouteView({ pid }: { pid: string | null }) {
  return (
    <div className="surface-host">
      <FleetView />
      <OperationsLedger pid={pid} />
    </div>
  );
}

export default function ControlRoomApp() {
  const [route] = useCrRoute();
  const { data: overview } = useOverview();

  /* arrival motion (sparklines draw in once) — prototype enliven() */
  useEffect(() => {
    const id = requestAnimationFrame(() => {
      document.querySelector(".cr-root")?.classList.add("arrive");
    });
    return () => cancelAnimationFrame(id);
  }, [route.view]);

  const isObs = route.view === "observatory";
  const focusPid =
    route.view === "desk"
      ? route.deskId
      : route.view === "observatory" || route.view === "review"
        ? route.pid
        : route.view === "operations"
          ? route.pid ?? undefined
          : undefined;
  const focusName = focusPid
    ? overview?.portfolios?.find((portfolio) => portfolio.id === focusPid)?.name
    : undefined;

  return (
    <div className={"cr-root" + (isObs ? " cr-obs" : "")}>
      {SANDBOX ? (
        <div className="cr-sandbox-badge" role="status" title="Local sandbox: copied data, no Telegram, paid AI off unless enabled">
          DEV SANDBOX
        </div>
      ) : null}
      <CrErrorBoundary>
        <BulkOperationsProvider>
          <Topbar />
          {route.view === "fleet" ? (
            <>
              <FleetRouteView route={route} />
              <BottomStrip view="fleet" />
            </>
          ) : route.view === "desk" ? (
            <>
              <PortfolioWorkspace route={route} />
              <BottomStrip
                view="portfolio"
                focusName={focusName}
                focusPid={route.deskId}
                observatoryPid={route.deskId}
                authorizePid={route.deskId}
              />
            </>
          ) : route.view === "operations" ? (
            <>
              <OperationsRouteView pid={route.pid} />
              <BottomStrip
                view={route.pid ? "portfolio" : "fleet"}
                focusName={focusName}
                focusPid={route.pid}
                observatoryPid={route.pid}
                authorizePid={route.pid}
              />
            </>
          ) : route.view === "review" ? (
            <>
              <ReviewView pid={route.pid} urlState={route.state} mode={route.mode} />
              <BottomStrip
                view="approve"
                focusName={focusName}
                focusPid={route.pid}
                observatoryPid={route.pid}
                authorizePid={route.pid}
                mode={route.mode}
              />
            </>
          ) : route.view === "observatory" ? (
            <>
              <ObservatoryView
                pid={route.pid}
                phase={route.phase}
                mode={route.mode}
                launchMs={route.launchMs}
              />
              <BottomStrip
                view="analyze"
                focusName={focusName}
                focusPid={route.pid}
                observatoryPid={route.pid}
                authorizePid={route.pid}
                mode={route.mode}
              />
            </>
          ) : import.meta.env.DEV && !SANDBOX ? (
            <>
              <ParityHarness />
              <BottomStrip view="fleet" />
            </>
          ) : (
            <>
              <FleetView />
              <BottomStrip view="fleet" />
            </>
          )}
        </BulkOperationsProvider>
      </CrErrorBoundary>
    </div>
  );
}
