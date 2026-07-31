/** Control Room UI selection — Control Room is the default after cutover.
 *  `?ui=control` selects it; `?ui=classic` preserves the classic fallback.
 *  An explicit selection persists in localStorage["gscott-ui"]. */

const KEY = "gscott-ui";

export type UiMode = "control" | "classic";

export function resolveUiMode(param: string | null, persisted: string | null): UiMode {
  if (param === "control" || param === "classic") return param;
  return persisted === "classic" ? "classic" : "control";
}

export function isControlRoom(): boolean {
  try {
    const param = new URLSearchParams(window.location.search).get("ui");
    const mode = resolveUiMode(param, localStorage.getItem(KEY));
    if (param === "control" || param === "classic") {
      localStorage.setItem(KEY, mode);
    }
    return mode === "control";
  } catch (e) {
    console.error("[control-room] flag read failed:", e);
    return true;
  }
}

export function switchToClassic(): void {
  try {
    localStorage.setItem(KEY, "classic");
  } catch (e) {
    console.error("[control-room] classic selection failed:", e);
  }
  const url = new URL(window.location.href);
  url.searchParams.set("ui", "classic");
  url.hash = "";
  window.location.href = url.toString();
}
