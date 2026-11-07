// The opt-in switch for the new Liquid Metal shell. Classic stays the default until Greg flips it.
// ?world=1 turns it on for this browser and ?world=0 turns it off.
import { useSyncExternalStore } from "react";
import type { CrRoute } from "../router";

/** The world needs this much width: below it the top bar clips and the orbs and panels collide,
 *  so phones and portrait tablets keep the dashboard they already have. */
export const WORLD_MIN_WIDTH = 1000;
const FITS_QUERY = `(min-width: ${WORLD_MIN_WIDTH}px)`;

export function useWorldFits(): boolean {
  return useSyncExternalStore(
    (onChange) => {
      if (typeof window.matchMedia !== "function") return () => {};
      const mql = window.matchMedia(FITS_QUERY);
      mql.addEventListener("change", onChange);
      return () => mql.removeEventListener("change", onChange);
    },
    () => (typeof window.matchMedia === "function" ? window.matchMedia(FITS_QUERY).matches : false),
    () => false,
  );
}

const KEY = "mcr-world";

function storedOn(): boolean {
  try {
    return localStorage.getItem(KEY) === "on";
  } catch (err) {
    console.error("[world] could not read the view switch", err);
    return false;
  }
}

export function setWorldOn(on: boolean): void {
  try {
    if (on) localStorage.setItem(KEY, "on");
    else localStorage.removeItem(KEY);
  } catch (err) {
    console.error("[world] could not save the view switch", err);
  }
}

export function readWorldSwitch(search: string = location.search): boolean {
  const q = new URLSearchParams(search).get("world");
  if (q === "1") {
    setWorldOn(true);
    return true;
  }
  if (q === "0") {
    setWorldOn(false);
    return false;
  }
  return storedOn();
}

/** Everything except the developer-only parity page opens in the world when the switch is on. */
export function worldHandles(route: CrRoute): boolean {
  return route.view !== "parity";
}
