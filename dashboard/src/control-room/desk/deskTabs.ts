/** Which tab a desk route belongs to. */

import type { CrRoute } from "../router";

export type DeskTab = "holdings" | "watchlist" | "history" | "journal" | "intelligence" | "settings";

export function deskTabOf(route: Extract<CrRoute, { view: "desk" }>): DeskTab {
  if (route.panel === "journal") return "journal";
  if (route.panel === "intelligence") return "intelligence";
  if (route.panel === "settings" || route.panel === "emergency" || route.panel === "commands") return "settings";
  if (route.workspace === "watchlist") return "watchlist";
  if (route.workspace === "history") return "history";
  return "holdings";
}

/** How long ago, in the fewest honest words. */
export function agoLabel(iso: string | null | undefined, now = Date.now()): string | null {
  if (!iso) return null;
  const at = Date.parse(iso);
  if (!Number.isFinite(at)) return null;
  const mins = Math.max(0, Math.round((now - at) / 60000));
  if (mins < 1) return "just now";
  if (mins < 60) return `${mins}m ago`;
  if (mins < 60 * 48) return `${Math.round(mins / 60)}h ago`;
  return `${Math.round(mins / 1440)}d ago`;
}
