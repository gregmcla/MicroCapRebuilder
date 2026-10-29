/** The phone strip: Fleet, then every desk in roster order. Swiping moves one
 *  place along it and keeps the section you are reading, so MAX's journal
 *  swipes to the next desk's journal. Task panels (commands, settings, manual,
 *  emergency) belong to one desk, so a swipe lands on the next desk's positions. */

import { to, type CrRoute } from "../router";

export type Place = { id: "fleet" } | { id: string; name: string };

/** The desks on the strip: the same set and order as Home (FleetView). */
export function stripDesks<T extends { id: string; name: string; status?: string }>(portfolios: T[]): T[] {
  return portfolios.filter((p) => p.status !== "retired" && p.status !== "paused");
}

export function placesOf(portfolios: { id: string; name: string }[]): Place[] {
  return [{ id: "fleet" }, ...portfolios.map((p) => ({ id: p.id, name: p.name }))];
}

/** The place a route belongs to, or null for screens outside the strip. */
function placeOf(route: CrRoute): string | null {
  if (route.view === "fleet") return "fleet";
  if (route.view === "desk") return route.deskId;
  if (route.view === "operations") return route.pid ?? "fleet";
  return null;
}

function pathFor(route: CrRoute, target: string): string {
  if (target === "fleet") return to.fleet;
  if (route.view === "operations") return to.operations(target);
  if (route.view === "desk") {
    if (route.panel === "journal") return to.journal(target);
    if (route.panel === "intelligence") return to.intelligence(target, route.intelligenceSection ?? "snapshot");
    if (route.panel === null) return to.workspace(target, route.workspace);
  }
  return to.desk(target);
}

export function neighbourPath(route: CrRoute, dir: -1 | 1, places: Place[]): string | null {
  const here = placeOf(route);
  if (here === null) return null;
  const index = places.findIndex((p) => p.id === here);
  if (index < 0) return to.fleet;
  const next = places[index + dir];
  return next ? pathFor(route, next.id) : null;
}
