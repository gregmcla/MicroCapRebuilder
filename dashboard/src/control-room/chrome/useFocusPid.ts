import { useCrRoute } from "../router";

/** The desk the current page is about, if any. */
export function useFocusPid(): string | null {
  const [route] = useCrRoute();
  if (route.view === "desk") return route.deskId;
  if (route.view === "review" || route.view === "observatory" || route.view === "operations") return route.pid;
  return null;
}
