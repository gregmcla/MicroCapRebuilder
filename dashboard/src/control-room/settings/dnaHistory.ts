// A desk's Strategy DNA versions (server: scripts/dna_history.py). Each version
// keeps the DNA text and the settings derived from it, and restoring one puts
// both back through the same validated config route Settings saves through.
// Shared by Classic and Liquid Metal; `title` gives Liquid Metal's casing.
import type { DnaHistoryEntry } from "../lib/types";
import { readPath, type FieldDef } from "./settingsDraft";
import { GROUPS } from "./settingsGroups";

/** Versions a list shows before "Show all". */
export const SHOWN_AT_FIRST = 5;

interface Casing {
  title?: boolean;
}

/** Title Case, leaving initials such as PM and DNA alone (as SettingsPane does). */
const titleCase = (s: string) => s.replace(/(^|[\s(])([a-z])/g, (_, a: string, b: string) => a + b.toUpperCase());

export function sourceLabel(entry: DnaHistoryEntry, { title = false }: Casing = {}): string {
  const say = (sentence: string) => (title ? titleCase(sentence) : sentence);
  switch (entry.source) {
    case "settings":
      return say("Saved in Settings");
    case "chat":
      return say("From a Talk First chat");
    case "rollback":
      return say("Restored");
    case "created":
      return say("Desk created");
    case "forked":
      // The parent is a desk id; it keeps its own casing.
      return entry.parent_id ? `${say("Forked from")} ${entry.parent_id}` : say("Forked from another desk");
    case "baseline":
      return say("Before history began");
    default:
      return say("Saved");
  }
}

const sameText = (a: unknown, b: unknown) => String(a ?? "").trim() === String(b ?? "").trim();
const orNull = (value: unknown) => (value === undefined ? null : value);

/** True when the config holds this version's text and every one of its settings. */
export function isCurrent(entry: DnaHistoryEntry, config: Record<string, unknown> | undefined): boolean {
  if (!config) return false;
  if (!sameText(entry.dna, config.strategy_dna)) return false;
  return Object.entries(entry.settings ?? {}).every(
    ([path, value]) => JSON.stringify(orNull(readPath(config, path))) === JSON.stringify(orNull(value)),
  );
}

/** The newest version the config matches, or null when none does
 *  (for example after a change made outside Settings). */
export function currentVersion(entries: DnaHistoryEntry[], config: Record<string, unknown> | undefined): number | null {
  let newest: number | null = null;
  for (const entry of entries) {
    if (isCurrent(entry, config) && (newest == null || entry.version > newest)) newest = entry.version;
  }
  return newest;
}

// The settings a version restores, as Settings shows them, in Settings' order.
// The enforcement switches that travel with a number are not listed: they
// follow the number they belong to.
const RESTORED_FIELDS: FieldDef[] = GROUPS.flatMap((group) => group.fields);

function shown(value: unknown, field: FieldDef, title: boolean): string {
  if (value === null || value === undefined || (field.kind === "limit" && value === 999)) {
    if (field.kind === "limit") return title ? "No Limit" : "No limit";
    return title ? "Not Set" : "Not set";
  }
  return String(value);
}

export interface RestoreLine {
  label: string;
  now: string;
  restored: string;
}

/** The settings that change if this version is restored: now and restored. */
export function restoreDiff(
  entry: DnaHistoryEntry,
  config: Record<string, unknown> | undefined,
  { title = false }: Casing = {},
): RestoreLine[] {
  const lines: RestoreLine[] = [];
  const recorded = entry.settings ?? {};
  for (const field of RESTORED_FIELDS) {
    // A version records the key a restore writes. Market caps are recorded
    // under universe.filters while Settings shows discovery.filters, so match
    // any key the field owns and compare at that key.
    const key = (field.paths ?? [field.path]).find((path) => path in recorded);
    if (key === undefined) continue;
    const now = orNull(readPath(config ?? {}, key));
    const restored = orNull(recorded[key]);
    if (JSON.stringify(now) === JSON.stringify(restored)) continue;
    lines.push({
      label: title ? titleCase(field.label) : field.label,
      now: shown(now, field, title),
      restored: shown(restored, field, title),
    });
  }
  return lines;
}

/** True when restoring this version changes the DNA text itself. */
export function textChanges(entry: DnaHistoryEntry, config: Record<string, unknown> | undefined): boolean {
  return !sameText(entry.dna, config?.strategy_dna);
}

/** The first non-empty line of the DNA, shortened for a list row. */
export function firstLine(text: string, max = 110): string {
  const line = (text ?? "").split("\n").map((l) => l.trim()).find(Boolean);
  if (!line) return "No text";
  return line.length > max ? `${line.slice(0, max - 1).trimEnd()}…` : line;
}

export function historyDate(value: string | null, { title = false }: Casing = {}): string {
  if (!value) return title ? "Date Not Recorded" : "Date not recorded";
  const parsed = new Date(value);
  if (Number.isNaN(parsed.getTime())) return value;
  return parsed.toLocaleString("en-US", {
    month: "short",
    day: "numeric",
    year: "numeric",
    hour: "numeric",
    minute: "2-digit",
  });
}
