/** MCR has one operator UI. Kept as a compatibility shim for old imports and
 * URLs; even `?ui=classic` resolves to the Control Room. */

export type UiMode = "control";

export function resolveUiMode(_param: string | null, _persisted?: string | null): UiMode {
  return "control";
}

export function isControlRoom(): boolean {
  return true;
}
