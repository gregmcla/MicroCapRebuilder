/** The phone frame ("The Strip"): the route's page in a scrolling content host,
 *  with the place bar under the thumb. Sideways swipes move along Fleet and
 *  the desks. Desktop never renders this. */

import { useCallback, useMemo, useRef, type ReactNode } from "react";
import { useOverview } from "../lib/hooks";
import { useCrRoute, type CrRoute } from "../router";
import { neighbourPath, placesOf, stripDesks } from "./places";
import { useStripSwipe } from "./swipe";

export default function PhoneShell({ route, children }: { route: CrRoute; children: ReactNode }) {
  const [, go] = useCrRoute();
  const { data: overview } = useOverview();
  const places = useMemo(() => placesOf(stripDesks(overview?.portfolios ?? [])), [overview]);
  const host = useRef<HTMLDivElement>(null);
  const canGo = useCallback((dir: -1 | 1) => neighbourPath(route, dir, places) !== null, [route, places]);
  const onCommit = useCallback(
    (dir: -1 | 1) => {
      const path = neighbourPath(route, dir, places);
      if (path) go(path);
    },
    [route, places, go],
  );
  useStripSwipe(host, canGo, onCommit);

  return (
    <div className="phone-shell" data-view={route.view}>
      <div className="phone-content" ref={host}>
        {children}
      </div>
    </div>
  );
}
