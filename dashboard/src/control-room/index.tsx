/** Control Room — MCR's production operator shell. */

import { Component, useEffect, useState, type ReactNode } from "react";
import "./control-room.css";
import {
  useCrRoute,
  type CrRoute,
} from "./router";
import Topbar from "./chrome/Topbar";
import BottomStrip from "./chrome/BottomStrip";
import Toasts from "./chrome/Toasts";
import { isFailedAction } from "../lib/toastStore";
import FleetView from "./fleet/FleetView";
import ReviewView from "./review/ReviewView";
import ObservatoryView from "./observatory/ObservatoryView";
import PortfolioWorkspace from "./portfolio/PortfolioWorkspace";
import ParityHarness from "./parity/ParityHarness";
import PortfolioManagement from "./fleet/management/PortfolioManagement";
import { BulkOperationsProvider } from "./fleet/management/BulkOperationsContext";
import OperationsLedger from "./operations/OperationsLedger";
import PhoneHome from "./phone/PhoneHome";
import PhoneShell from "./phone/PhoneShell";
import { useIsPhone } from "./phone/useIsPhone";
import WorldApp from "./world/WorldApp";
import { readWorldSwitch, worldHandles, useWorldFits } from "./world/worldSwitch";
// Manage, Operations and Trade Review restyled in Home's language.
import "./surfaces.css";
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
  return (
    <div className="surface-host">
      <FleetView />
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

/** The page for a route, without chrome: desktop wraps it in the top bar and
 *  bottom strip, the phone in its own shell. */
function RoutePage({ route, phone = false }: { route: CrRoute; phone?: boolean }) {
  switch (route.view) {
    case "fleet":
      return phone && route.panel === null ? <PhoneHome /> : <FleetRouteView route={route} />;
    case "desk":
      return <PortfolioWorkspace route={route} />;
    case "operations":
      return <OperationsRouteView pid={route.pid} />;
    case "review":
      return <ReviewView pid={route.pid} urlState={route.state} mode={route.mode} />;
    case "observatory":
      return (
        <ObservatoryView
          pid={route.pid}
          phase={route.phase}
          mode={route.mode}
          launchMs={route.launchMs}
        />
      );
    default:
      return import.meta.env.DEV && !SANDBOX ? <ParityHarness /> : <FleetView />;
  }
}

export default function ControlRoomApp() {
  const [route] = useCrRoute();
  const phone = useIsPhone();
  const [worldOn] = useState(readWorldSwitch);
  const fits = useWorldFits();

  /* arrival motion (sparklines draw in once) — prototype enliven() */
  useEffect(() => {
    const id = requestAnimationFrame(() => {
      document.querySelector(".cr-root")?.classList.add("arrive");
    });
    return () => cancelAnimationFrame(id);
  }, [route.view]);

  const isObs = route.view === "observatory";
  const inWorld = worldOn && fits && worldHandles(route);

  return (
    <div className={inWorld ? "lm-root" : "cr-root" + (isObs ? " cr-obs" : "")}>
      {SANDBOX ? (
        <div className="cr-sandbox-badge" role="status" title="Local sandbox: copied data, paid AI off unless enabled">
          DEV SANDBOX
        </div>
      ) : null}
      <CrErrorBoundary>
        <BulkOperationsProvider>
          {inWorld ? (
            <WorldApp route={route} />
          ) : phone && !isObs ? (
            <PhoneShell route={route}>
              <RoutePage route={route} phone />
            </PhoneShell>
          ) : (
            <>
              <Topbar />
              <RoutePage route={route} />
              <BottomStrip />
            </>
          )}
        </BulkOperationsProvider>
      </CrErrorBoundary>
      {inWorld ? null : <Toasts look="cr" only={isFailedAction} />}
    </div>
  );
}
