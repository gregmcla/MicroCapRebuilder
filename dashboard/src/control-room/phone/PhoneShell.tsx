/** The phone frame ("The Strip"): the route's page in a scrolling content host,
 *  with the place bar under the thumb and sheets for tasks. Sideways swipes
 *  move along Fleet and the desks. Desktop never renders this. */

import { useCallback, useMemo, useRef, useState, type ReactNode } from "react";
import { useObligations, useOverview } from "../lib/hooks";
import { useCrRoute, type CrRoute } from "../router";
import { barModel } from "./barModel";
import PhoneBar from "./PhoneBar";
import { neighbourPath, placesOf, stripDesks } from "./places";
import Sheet from "./Sheet";
import { PhoneSheetContext, type PhoneSheetKind } from "./sheetContext";
import DeskActionsSheet from "./sheets/DeskActionsSheet";
import FleetActionsSheet from "./sheets/FleetActionsSheet";
import NavigatorSheet from "./sheets/NavigatorSheet";
import StatusSheet from "./sheets/StatusSheet";
import { useStripSwipe } from "./swipe";

export default function PhoneShell({ route, children }: { route: CrRoute; children: ReactNode }) {
  const [, go] = useCrRoute();
  const { data: overview } = useOverview();
  const { data: obligations } = useObligations();
  const desks = useMemo(() => stripDesks(overview?.portfolios ?? []), [overview]);
  const places = useMemo(() => placesOf(desks), [desks]);
  const nameOf = useCallback((id: string) => desks.find((d) => d.id === id)?.name, [desks]);
  const model = barModel(route, nameOf, obligations?.items ?? []);
  const [sheet, setSheet] = useState<PhoneSheetKind | null>(null);
  const close = useCallback(() => setSheet(null), []);
  const goAndClose = useCallback(
    (path: string) => {
      setSheet(null);
      go(path);
    },
    [go],
  );

  const host = useRef<HTMLDivElement>(null);
  const canGo = useCallback((dir: -1 | 1) => !sheet && neighbourPath(route, dir, places) !== null, [route, places, sheet]);
  const onCommit = useCallback(
    (dir: -1 | 1) => {
      const path = neighbourPath(route, dir, places);
      if (path) go(path);
    },
    [route, places, go],
  );
  useStripSwipe(host, canGo, onCommit);

  return (
    <PhoneSheetContext.Provider value={setSheet}>
      <div className="phone-shell" data-view={route.view}>
        <div className="phone-content" ref={host}>
          {children}
        </div>
        <PhoneBar model={model} onNav={() => setSheet("nav")} onActions={() => setSheet("actions")} go={go} />
        <Sheet open={sheet === "nav"} onClose={close} label="Go to" tall>
          <NavigatorSheet
            route={route}
            desks={desks.map((d) => ({ id: d.id, name: d.name, equity: d.equity, total_return_pct: d.total_return_pct }))}
            go={goAndClose}
          />
        </Sheet>
        <Sheet open={sheet === "actions"} onClose={close} label={model.actions === "fleet" ? "Fleet actions" : `${model.place} actions`}>
          {model.actions === "desk" && model.deskId ? (
            <DeskActionsSheet pid={model.deskId} name={model.place} go={goAndClose} />
          ) : (
            <FleetActionsSheet go={goAndClose} openStatus={() => setSheet("status")} />
          )}
        </Sheet>
        <Sheet open={sheet === "status"} onClose={close} label="Status">
          <StatusSheet />
        </Sheet>
      </div>
    </PhoneSheetContext.Provider>
  );
}
