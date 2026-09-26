type FieldKind = "text" | "textarea" | "number";

export interface FieldDef {
  path: string;
  label: string;
  detail: string;
  kind: FieldKind;
  step?: number;
  min?: number;
  max?: number;
}

export function readPath(root: Record<string, unknown>, path: string): unknown {
  return path.split(".").reduce<unknown>((value, key) => {
    if (!value || typeof value !== "object" || Array.isArray(value)) return undefined;
    return (value as Record<string, unknown>)[key];
  }, root);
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
