/** Hash router for the Control Room.
 *
 * Phase 4 keeps the four-place primary map and adds reload-safe local
 * workspaces/drawers beneath Fleet and Portfolio. Legacy `desk` and
 * `authorize` aliases remain readable, but canonical links use the product
 * terminology: portfolio and review.
 */

import { useCallback, useEffect, useState } from "react";

export type FleetPanel = "briefing" | "manage";
export type FleetBriefingSection = "summary" | "performance" | "exposure" | "learning";
export type PortfolioWorkspace = "positions" | "watchlist" | "history";
export type PortfolioPanel =
  | "journal"
  | "intelligence"
  | "commands"
  | "manual"
  | "settings"
  | "emergency";
export type IntelligenceSection = "snapshot" | "learning" | "record";
export type AnalysisMode = "full" | "buys_only" | "sells_only";
export type ManualTradeSide = "buy" | "sell";

export type CrRoute =
  | {
      view: "fleet";
      panel: FleetPanel | null;
      section: FleetBriefingSection | null;
    }
  | {
      view: "desk";
      deskId: string;
      workspace: PortfolioWorkspace;
      panel: PortfolioPanel | null;
      intelligenceSection: IntelligenceSection | null;
      intelligenceTicker: string | null;
      intelligenceTrace: string | null;
      position: string | null;
      journalVersion: string | null;
      manualSide: ManualTradeSide | null;
      manualTicker: string | null;
    }
  | { view: "operations"; pid: string | null }
  | {
      view: "observatory";
      pid: string;
      phase: string | null;
      mode: AnalysisMode;
      launchMs: number | null;
    }
  | { view: "review"; pid: string; state: string | null; mode: AnalysisMode }
  | { view: "parity" };

const FLEET: CrRoute = { view: "fleet", panel: null, section: null };
const FLEET_SECTIONS = new Set<FleetBriefingSection>([
  "summary",
  "performance",
  "exposure",
  "learning",
]);
const INTELLIGENCE_SECTIONS = new Set<IntelligenceSection>([
  "snapshot",
  "learning",
  "record",
]);

function decodeSegment(value: string | undefined): string | null {
  if (!value) return null;
  try {
    return decodeURIComponent(value);
  } catch {
    return null;
  }
}

function portfolioRoute(
  deskId: string,
  workspace: PortfolioWorkspace = "positions",
  extras: Partial<
    Pick<
      Extract<CrRoute, { view: "desk" }>,
      "panel" | "intelligenceSection" | "intelligenceTicker" | "intelligenceTrace" | "position"
      | "journalVersion" | "manualSide" | "manualTicker"
    >
  > = {},
): Extract<CrRoute, { view: "desk" }> {
  return {
    view: "desk",
    deskId,
    workspace,
    panel: extras.panel ?? null,
    intelligenceSection: extras.intelligenceSection ?? null,
    intelligenceTicker: extras.intelligenceTicker ?? null,
    intelligenceTrace: extras.intelligenceTrace ?? null,
    position: extras.position ?? null,
    journalVersion: extras.journalVersion ?? null,
    manualSide: extras.manualSide ?? null,
    manualTicker: extras.manualTicker ?? null,
  };
}

function analysisMode(value: string | null): AnalysisMode {
  return value === "buys_only" || value === "sells_only" ? value : "full";
}

function launchTime(value: string | null): number | null {
  if (!value) return null;
  const parsed = Number(value);
  return Number.isFinite(parsed) && parsed > 0 ? parsed : null;
}

export function parseHash(hash: string): CrRoute {
  const clean = hash.replace(/^#\/?/, "");
  const [pathPart, queryPart] = clean.split("?");
  const q = new URLSearchParams(queryPart ?? "");
  const seg = pathPart.split("/").filter(Boolean);

  if (seg[0] === "__parity") return { view: "parity" };

  if (seg[0] === "fleet") {
    if (!seg[1]) return FLEET;
    if (seg[1] === "manage" && !seg[2]) {
      return { view: "fleet", panel: "manage", section: null };
    }
    if (seg[1] === "briefing") {
      const rawSection = seg[2] ?? "summary";
      if (FLEET_SECTIONS.has(rawSection as FleetBriefingSection) && !seg[3]) {
        return {
          view: "fleet",
          panel: "briefing",
          section: rawSection as FleetBriefingSection,
        };
      }
    }
    return FLEET;
  }

  if ((seg[0] === "portfolio" || seg[0] === "desk") && seg[1]) {
    const deskId = decodeSegment(seg[1]);
    if (!deskId) return FLEET;
    const position = decodeSegment(q.get("position") ?? undefined);
    if (!seg[2]) return portfolioRoute(deskId, "positions", { position });
    if (seg[2] === "watchlist" && !seg[3]) {
      return portfolioRoute(deskId, "watchlist", { position });
    }
    if (seg[2] === "history" && !seg[3]) {
      return portfolioRoute(deskId, "history", { position });
    }
    if (seg[2] === "journal" && !seg[3]) {
      return portfolioRoute(deskId, "positions", {
        panel: "journal",
        journalVersion: decodeSegment(q.get("version") ?? undefined),
      });
    }
    if (seg[2] === "intelligence") {
      const section = (seg[3] ?? "snapshot") as IntelligenceSection;
      if (INTELLIGENCE_SECTIONS.has(section) && !seg[4]) {
        return portfolioRoute(deskId, "positions", {
          panel: "intelligence",
          intelligenceSection: section,
          intelligenceTicker: decodeSegment(q.get("ticker") ?? undefined),
          intelligenceTrace: decodeSegment(q.get("trace") ?? undefined),
        });
      }
    }
    if (seg[2] === "commands" && !seg[3]) {
      return portfolioRoute(deskId, "positions", { panel: "commands" });
    }
    if (seg[2] === "manual" && !seg[3]) {
      const rawSide = q.get("side");
      return portfolioRoute(deskId, "positions", {
        panel: "manual",
        manualSide: rawSide === "sell" ? "sell" : "buy",
        manualTicker: decodeSegment(q.get("ticker") ?? undefined),
      });
    }
    if (seg[2] === "settings" && !seg[3]) {
      return portfolioRoute(deskId, "positions", { panel: "settings" });
    }
    if (seg[2] === "emergency" && !seg[3]) {
      return portfolioRoute(deskId, "positions", { panel: "emergency" });
    }
    return FLEET;
  }

  if (seg[0] === "operations" && !seg[2]) {
    const pid = decodeSegment(seg[1]);
    return { view: "operations", pid };
  }

  if (seg[0] === "observatory" && seg[1] && !seg[2]) {
    const pid = decodeSegment(seg[1]);
    if (!pid) return FLEET;
    return {
      view: "observatory",
      pid,
      phase: q.get("phase"),
      mode: analysisMode(q.get("mode")),
      launchMs: launchTime(q.get("launch")),
    };
  }

  if ((seg[0] === "review" || seg[0] === "authorize") && seg[1] && !seg[2]) {
    const pid = decodeSegment(seg[1]);
    if (!pid) return FLEET;
    return { view: "review", pid, state: q.get("state"), mode: analysisMode(q.get("mode")) };
  }

  return FLEET;
}

export function useCrRoute(): [CrRoute, (path: string) => void] {
  const [route, setRoute] = useState<CrRoute>(() => parseHash(window.location.hash));
  useEffect(() => {
    const onHash = () => setRoute(parseHash(window.location.hash));
    window.addEventListener("hashchange", onHash);
    return () => window.removeEventListener("hashchange", onHash);
  }, []);
  const nav = useCallback((path: string) => {
    window.location.hash = path.startsWith("#") ? path.slice(1) : path;
  }, []);
  return [route, nav];
}

const enc = (value: string) => encodeURIComponent(value);

export const to = {
  fleet: "#/fleet",
  fleetBriefing: (section: FleetBriefingSection = "summary") =>
    section === "summary" ? "#/fleet/briefing" : `#/fleet/briefing/${section}`,
  fleetManage: "#/fleet/manage",
  desk: (id: string) => `#/portfolio/${enc(id)}`,
  workspace: (id: string, workspace: PortfolioWorkspace) =>
    workspace === "positions"
      ? `#/portfolio/${enc(id)}`
      : `#/portfolio/${enc(id)}/${workspace}`,
  watchlist: (id: string) => `#/portfolio/${enc(id)}/watchlist`,
  history: (id: string) => `#/portfolio/${enc(id)}/history`,
  journal: (id: string, version?: string | null) =>
    `#/portfolio/${enc(id)}/journal${version ? `?version=${enc(version)}` : ""}`,
  intelligence: (
    id: string,
    section: IntelligenceSection = "snapshot",
    focus?: { ticker?: string | null; trace?: string | null },
  ) => {
    const query = new URLSearchParams();
    if (focus?.ticker) query.set("ticker", focus.ticker);
    if (focus?.trace) query.set("trace", focus.trace);
    const qs = query.toString();
    return `#/portfolio/${enc(id)}/intelligence/${section}${qs ? `?${qs}` : ""}`;
  },
  commands: (id: string) => `#/portfolio/${enc(id)}/commands`,
  manualTrade: (
    id: string,
    side: ManualTradeSide = "buy",
    ticker?: string | null,
  ) => {
    const query = new URLSearchParams({ side });
    if (ticker) query.set("ticker", ticker);
    return `#/portfolio/${enc(id)}/manual?${query.toString()}`;
  },
  settings: (id: string) => `#/portfolio/${enc(id)}/settings`,
  emergency: (id: string) => `#/portfolio/${enc(id)}/emergency`,
  position: (id: string, ticker: string, workspace: PortfolioWorkspace = "positions") =>
    `${to.workspace(id, workspace)}?position=${enc(ticker)}`,
  operations: (pid?: string | null) => (pid ? `#/operations/${enc(pid)}` : "#/operations"),
  observatory: (
    pid: string,
    phase?: string,
    mode: AnalysisMode = "full",
    launchMs?: number,
  ) => {
    const query = new URLSearchParams();
    if (phase) query.set("phase", phase);
    if (mode !== "full") query.set("mode", mode);
    if (launchMs != null) query.set("launch", String(launchMs));
    const qs = query.toString();
    return `#/observatory/${enc(pid)}${qs ? `?${qs}` : ""}`;
  },
  review: (pid: string, state?: string, mode: AnalysisMode = "full") => {
    const query = new URLSearchParams();
    if (state) query.set("state", state);
    if (mode !== "full") query.set("mode", mode);
    const qs = query.toString();
    return `#/review/${enc(pid)}${qs ? `?${qs}` : ""}`;
  },
  parity: "#/__parity",
};
