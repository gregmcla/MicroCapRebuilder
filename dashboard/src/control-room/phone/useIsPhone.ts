/** Phone breakpoint, live. Matches the 760px line every rule in phone.css uses,
 *  so the phone shell and the phone stylesheet switch together. */

import { useSyncExternalStore } from "react";

export const PHONE_QUERY = "(max-width: 760px)";

type MatchMedia = ((query: string) => MediaQueryList) | undefined;

const browserMatchMedia = (): MatchMedia =>
  typeof window !== "undefined" && typeof window.matchMedia === "function"
    ? window.matchMedia.bind(window)
    : undefined;

export function phoneSnapshot(matchMedia: MatchMedia): boolean {
  return matchMedia ? matchMedia(PHONE_QUERY).matches : false;
}

export function subscribePhone(matchMedia: MatchMedia, onChange: () => void): () => void {
  if (!matchMedia) return () => {};
  const mql = matchMedia(PHONE_QUERY);
  mql.addEventListener("change", onChange);
  return () => mql.removeEventListener("change", onChange);
}

export function useIsPhone(): boolean {
  return useSyncExternalStore(
    (onChange) => subscribePhone(browserMatchMedia(), onChange),
    () => phoneSnapshot(browserMatchMedia()),
    () => false,
  );
}
