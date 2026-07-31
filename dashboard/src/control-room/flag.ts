/** Control Room UI selection — Control Room is the default after cutover.
 *  `?ui=control` selects it; `?ui=classic` preserves the classic fallback.
 *  Classic is URL-scoped so an old browser preference cannot override cutover. */

export type UiMode = "control" | "classic";

export function resolveUiMode(param: string | null, _persisted?: string | null): UiMode {
  if (param === "control" || param === "classic") return param;
  return "control";
}

export function isControlRoom(): boolean {
  try {
    const param = new URLSearchParams(window.location.search).get("ui");
    return resolveUiMode(param) === "control";
  } catch (e) {
    console.error("[control-room] flag read failed:", e);
    return true;
  }
}

export function switchToClassic(): void {
  const url = new URL(window.location.href);
  url.searchParams.set("ui", "classic");
  url.hash = "";
  window.location.href = url.toString();
}
