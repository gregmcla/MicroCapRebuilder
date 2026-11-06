// The opt-in switch for the new Liquid Metal shell. Classic stays the default until Greg flips it.
// ?world=1 turns it on for this browser and ?world=0 turns it off.
import type { CrRoute } from "../router";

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

/** The routes the world can show so far. Anything else still opens in Classic. */
export function worldHandles(route: CrRoute): boolean {
  if (route.view === "fleet") return route.panel === null;
  if (route.view === "desk") return route.panel === null && !route.position;
  return false;
}
