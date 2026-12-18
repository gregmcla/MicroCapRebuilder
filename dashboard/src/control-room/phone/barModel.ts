/** What the phone's bottom bar says for a route: the place and section, which
 *  action sheet ⋯ opens, whether a page with its own review bar replaces it,
 *  and the fleet's Trade Review count. */

import type { Obligation } from "../lib/types";
import type { CrRoute, PortfolioPanel } from "../router";

export interface BarModel {
  place: string;
  section: string | null;
  actions: "fleet" | "desk";
  deskId: string | null;
  hidden: boolean;
  pending: { total: number; firstPid: string } | null;
}

const WORKSPACE_LABEL = { positions: null, watchlist: "Watchlist", history: "History" } as const;
// Talk First is desktop only: on a phone its link shows the desk, so the bar
// names the desk's workspace rather than a panel the phone does not have.
const PANEL_LABEL: Record<Exclude<PortfolioPanel, "talk">, string> = {
  journal: "Journal",
  intelligence: "Intelligence",
  commands: "Commands",
  manual: "Manual trade",
  settings: "Settings",
  emergency: "Emergency actions",
};

export function pendingAcrossFleet(obligations: Obligation[]): BarModel["pending"] {
  const batches = obligations.filter((o) => o.kind === "pending_batch");
  if (!batches.length) return null;
  const total = batches.reduce((sum, o) => sum + (o.batch?.total ?? (o.batch ? o.batch.buys + o.batch.sells : 0)), 0);
  return { total, firstPid: batches[0].portfolio_id };
}

export function barModel(
  route: CrRoute,
  nameOf: (id: string) => string | undefined,
  obligations: Obligation[],
): BarModel {
  const pending = pendingAcrossFleet(obligations);
  const fleet = (section: string | null): BarModel => ({ place: "Fleet", section, actions: "fleet", deskId: null, hidden: false, pending });
  const desk = (id: string, section: string | null, hidden = false): BarModel => ({
    place: nameOf(id) ?? id,
    section,
    actions: "desk",
    deskId: id,
    hidden,
    pending,
  });
  switch (route.view) {
    case "fleet":
      return fleet(route.panel === "manage" ? "Manage" : null);
    case "operations":
      return route.pid ? desk(route.pid, "Operations") : fleet("Operations");
    case "review":
      return desk(route.pid, "Trade Review");
    case "desk":
      return route.panel && route.panel !== "talk"
        ? desk(route.deskId, PANEL_LABEL[route.panel], route.panel === "settings" || route.panel === "manual")
        : desk(route.deskId, WORKSPACE_LABEL[route.workspace]);
    default:
      return fleet(null);
  }
}
