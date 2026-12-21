import type { PortfolioMeta } from "../../lib/types";

export interface DeskNotice {
  /** The desk's own name when the registry knows it, else its id. */
  name: string;
  /** "paused", "retired", or "unknown" when no registry row has this id. */
  state: "paused" | "retired" | "unknown";
  title: string;
  lead: string;
}

/** What to say when a desk has no live book on screen. Overview lists only desks in rotation, so a paused
 *  or retired desk is looked up in the whole registry and named, never reported as an unknown portfolio. */
export function deskNotice(id: string, registry: readonly PortfolioMeta[] | undefined): DeskNotice {
  const meta = registry?.find((p) => p.id === id);
  if (meta?.status === "paused") {
    return {
      name: meta.name,
      state: "paused",
      title: `${meta.name} is paused`,
      lead: "It is out of rotation, so there is no live book to show and it cannot execute. Its history and records are still kept, and you can resume it from Fleet.",
    };
  }
  if (meta?.status === "retired") {
    return {
      name: meta.name,
      state: "retired",
      title: `${meta.name} is retired`,
      lead: "It is out of rotation for good, so there is no live book to show. Its history and records are still kept.",
    };
  }
  return {
    name: meta?.name ?? id,
    state: "unknown",
    title: "No desk has this id",
    lead: `Nothing in the registry is called ${id}. It may have been deleted.`,
  };
}
