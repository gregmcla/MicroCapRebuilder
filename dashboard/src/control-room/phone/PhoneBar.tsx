/** The only chrome on the phone: where you are (tap to go anywhere), Trade
 *  Review when proposals wait anywhere in the fleet, and ⋯ for actions. */

import type { BarModel } from "./barModel";
import { to } from "../router";

export default function PhoneBar({
  model,
  onNav,
  onActions,
  go,
}: {
  model: BarModel;
  onNav: () => void;
  onActions: () => void;
  go: (path: string) => void;
}) {
  if (model.hidden) return null;
  return (
    <nav className="phone-bar" aria-label="Place">
      <button type="button" className="phone-place" onClick={onNav} aria-label={`Go to. Now: ${model.place}${model.section ? ` ${model.section}` : ""}`}>
        <b>{model.place}</b>
        {model.section ? <span>{model.section}</span> : null}
        <svg width="12" height="12" viewBox="0 0 12 12" aria-hidden="true">
          <path d="M3 7.5 6 4.5 9 7.5" fill="none" stroke="currentColor" strokeWidth="1.6" strokeLinecap="round" />
        </svg>
      </button>
      {model.pending && model.section !== "Trade Review" ? (
        <button type="button" className="phone-review" onClick={() => go(to.review(model.pending!.firstPid))}>
          Trade Review <span className="mono">{model.pending.total}</span>
        </button>
      ) : null}
      <button type="button" className="phone-more" onClick={onActions} aria-label={model.actions === "fleet" ? "Fleet actions" : `${model.place} actions`}>
        ⋯
      </button>
    </nav>
  );
}
