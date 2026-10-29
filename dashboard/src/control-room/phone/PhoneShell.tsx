/** The phone frame ("The Strip"): the route's page in a scrolling content host,
 *  with the place bar under the thumb. Desktop never renders this. */

import type { ReactNode } from "react";
import type { CrRoute } from "../router";

export default function PhoneShell({ route, children }: { route: CrRoute; children: ReactNode }) {
  return (
    <div className="phone-shell" data-view={route.view}>
      <div className="phone-content">{children}</div>
    </div>
  );
}
