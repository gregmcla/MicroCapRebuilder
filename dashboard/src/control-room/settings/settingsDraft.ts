type FieldKind = "text" | "textarea" | "number" | "switch";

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
// treats a missing memory_enabled / journal_enabled as enabled.
export function switchValue(config: Record<string, unknown>, field: FieldDef): boolean {
  return fieldPaths(field).every((path) => readPath(config, path) !== false);
}

// Only explicit edits to rendered fields can participate in review or save.
// Missing optional keys and disabled (null) controls must stay untouched.
export function settingsChanges(
  config: Record<string, unknown> | undefined,
  draft: Record<string, string>,
  fields: FieldDef[],
) {
  if (!config) return [];
  return fields.flatMap((field) => {
    if (field.kind === "switch") {
      if (!Object.hasOwn(draft, field.path)) return [];
      const before = switchValue(config, field);
      const after = draft[field.path] === "true";
      return before === after ? [] : [{ field, before, after, error: null as string | null }];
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

// The PUT body for reviewed edits: every key a field owns gets its new value.
export function changesToSave(changed: ReturnType<typeof settingsChanges>): Record<string, unknown> {
  const changes: Record<string, unknown> = {};
  changed.forEach((item) => fieldPaths(item.field).forEach((path) => writePath(changes, path, item.after)));
  return changes;
}
