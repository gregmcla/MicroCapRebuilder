// "limit" is an optional whole number where blank means no limit (null).
// "model" picks one of `options`; a missing key reads as `fallback`.
type FieldKind = "text" | "textarea" | "number" | "switch" | "limit" | "model";

export interface FieldDef {
  path: string;
  label: string;
  detail: string;
  kind: FieldKind;
  step?: number;
  min?: number;
  max?: number;
  // A switch can own several config keys; it writes the same value to each.
  paths?: string[];
  // Keys that must change together with this one (dotted paths → values),
  // e.g. a holdings limit and its enforcement flags. Replaces `paths` on save.
  writes?: (after: unknown) => Record<string, unknown>;
  options?: Array<{ value: string; label: string }>;
  fallback?: string;
  // A switch whose keys are On only when they hold exactly this value (e.g.
  // "hard" or true). A missing key then reads Off. Pair with `writes` to
  // store the Off value.
  onValue?: unknown;
  // A switch that is On unless a key holds exactly this value (e.g. "classic"):
  // new behaviour that is on by default, so a missing key reads On. Pair with
  // `writes` to store both values.
  offValue?: unknown;
  // This setting only does anything while another switch (by its path) is on.
  // It stays editable; the form shows it greyed with `note` while that switch is off.
  onlyWhenOn?: { path: string; note: string };
}

export function readPath(root: Record<string, unknown>, path: string): unknown {
  return path.split(".").reduce<unknown>((value, key) => {
    if (!value || typeof value !== "object" || Array.isArray(value)) return undefined;
    return (value as Record<string, unknown>)[key];
  }, root);
}

function fieldPaths(field: FieldDef): string[] {
  return field.paths ?? [field.path];
}

// A switch reads on unless any of its keys is explicitly false: the server
// treats a missing memory_enabled / journal_enabled as enabled. A switch with
// `onValue` is the opposite: off unless every key holds that value. A switch
// with `offValue` reads on unless a key holds that value.
export function switchValue(config: Record<string, unknown>, field: FieldDef): boolean {
  if (field.onValue !== undefined) {
    return fieldPaths(field).every((path) => readPath(config, path) === field.onValue);
  }
  if (field.offValue !== undefined) {
    return fieldPaths(field).every((path) => readPath(config, path) !== field.offValue);
  }
  return fieldPaths(field).every((path) => readPath(config, path) !== false);
}

/** The note to show when a setting depends on a switch that is currently off
 *  (draft first, then the saved config), else null. The switch it names reads
 *  on unless explicitly false, like Market Regime. */
export function inactiveNote(
  config: Record<string, unknown> | undefined,
  draft: Record<string, string>,
  field: FieldDef,
): string | null {
  const dependency = field.onlyWhenOn;
  if (!dependency) return null;
  const drafted = draft[dependency.path];
  const on = drafted != null ? drafted === "true" : readPath(config ?? {}, dependency.path) !== false;
  return on ? null : dependency.note;
}

export interface SettingsChange {
  field: FieldDef;
  before: unknown;
  after: unknown;
  error: string | null;
}

// Only explicit edits to rendered fields can participate in review or save.
// Missing optional keys and disabled (null) controls must stay untouched.
export function settingsChanges(
  config: Record<string, unknown> | undefined,
  draft: Record<string, string>,
  fields: FieldDef[],
) {
  if (!config) return [];
  return fields.flatMap((field): SettingsChange[] => {
    if (field.kind === "switch") {
      if (!Object.hasOwn(draft, field.path)) return [];
      const before = switchValue(config, field);
      const after = draft[field.path] === "true";
      return before === after ? [] : [{ field, before, after, error: null as string | null }];
    }
    if (field.kind === "model") {
      if (!Object.hasOwn(draft, field.path)) return [];
      const stored = readPath(config, field.path);
      const before = typeof stored === "string" && stored ? stored : field.fallback ?? null;
      const after = draft[field.path];
      const known = (field.options ?? []).some((option) => option.value === after);
      if (before === after) return [];
      return [{ field, before, after, error: known ? null : "Choose a model from the list." }];
    }
    if (field.kind === "limit") {
      if (!Object.hasOwn(draft, field.path)) return [];
      const stored = readPath(config, field.path);
      // 999 is the legacy spelling of "unbounded".
      const before = typeof stored === "number" && stored !== 999 ? stored : null;
      const raw = draft[field.path].trim();
      const parsed = Number(raw);
      let after: number | null = raw ? parsed : null;
      let error: string | null = null;
      if (raw && (!Number.isInteger(parsed) || (field.min != null && parsed < field.min)
        || (field.max != null && parsed > field.max))) {
        error = `Enter a whole number from ${field.min ?? 1} to ${field.max ?? 998}, or leave blank for no limit.`;
        after = Number.isFinite(parsed) ? parsed : null;
      }
      return before === after && !error ? [] : [{ field, before, after, error }];
    }
    const before = readPath(config, field.path);
    if (before == null || !Object.hasOwn(draft, field.path)) return [];
    const raw = draft[field.path];
    let after: unknown = raw;
    let error: string | null = null;
    if (field.kind === "number") {
      const parsed = Number(raw);
      if (!raw.trim() || !Number.isFinite(parsed)) {
        error = "Enter a finite number.";
      } else if (field.min != null && parsed < field.min) {
        error = `Minimum ${field.min}.`;
      } else if (field.max != null && parsed > field.max) {
        error = `Maximum ${field.max}.`;
      }
      after = parsed;
    } else if (!raw.trim()) {
      error = "This value cannot be empty.";
    }
    return Object.is(before, after) && !error ? [] : [{ field, before, after, error }];
  });
}

export function writePath(root: Record<string, unknown>, path: string, value: unknown) {
  const keys = path.split(".");
  let node = root;
  keys.forEach((key, index) => {
    if (index === keys.length - 1) {
      node[key] = value;
      return;
    }
    const current = node[key];
    if (!current || typeof current !== "object" || Array.isArray(current)) {
      node[key] = {};
    }
    node = node[key] as Record<string, unknown>;
  });
}

// Keys that change only the PM's brief. The server saves a change made of these
// alone without a watchlist rescan (PROMPT_ONLY_CONFIG_KEYS in
// api/routes/portfolios.py; keep the two lists the same).
export const PROMPT_ONLY_KEYS: ReadonlySet<string> = new Set([
  "price_facts_prompt",
  "candidate_tail_prompt",
  "candidate_tail_size",
  "social_heat_prompt",
  "audience_facts_prompt",
  "factor_efficacy_prompt",
  "ai_effort",
  "ai_model",
  "ai_provider",
  "journal_ai_model",
  "journal_ai_provider",
]);

// Whether saving this PUT body starts a watchlist rescan. No body, no rescan.
export function savesWithRescan(changes: Record<string, unknown>): boolean {
  const keys = Object.keys(changes);
  return keys.length > 0 && !keys.every((key) => PROMPT_ONLY_KEYS.has(key));
}

// The PUT body for reviewed edits: every key a field owns gets its new value.
export function changesToSave(changed: ReturnType<typeof settingsChanges>): Record<string, unknown> {
  const changes: Record<string, unknown> = {};
  changed.forEach((item) => {
    if (item.field.writes) {
      Object.entries(item.field.writes(item.after)).forEach(([path, value]) => writePath(changes, path, value));
      return;
    }
    fieldPaths(item.field).forEach((path) => writePath(changes, path, item.after));
  });
  return changes;
}
