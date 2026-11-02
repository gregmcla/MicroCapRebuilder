/** Fleet in the top bar: a menu of Home and every desk in rotation, in roster
 *  order, with each desk's value and today's move. It replaced the desk rail
 *  on the desk page (2026-11-02), so it is the way between desks. */

import { useEffect, useRef, useState } from "react";
import { pct, sgn, usd } from "../lib/format";
import { useOverview } from "../lib/hooks";
import { to, useCrRoute } from "../router";

export default function FleetMenu({ on }: { on: boolean }) {
  const [route] = useCrRoute();
  const { data: overview } = useOverview();
  const [open, setOpen] = useState(false);
  const root = useRef<HTMLDivElement>(null);
  const desks = (overview?.portfolios ?? []).filter(
    (p) => p.status !== "retired" && p.status !== "paused",
  );
  const current = route.view === "desk" ? route.deskId : null;
  const home = route.view === "fleet" && route.panel !== "manage";

  useEffect(() => {
    if (!open) return;
    const away = (e: PointerEvent) => {
      if (!root.current?.contains(e.target as Node)) setOpen(false);
    };
    const key = (e: KeyboardEvent) => {
      if (e.key === "Escape") setOpen(false);
    };
    document.addEventListener("pointerdown", away);
    document.addEventListener("keydown", key);
    return () => {
      document.removeEventListener("pointerdown", away);
      document.removeEventListener("keydown", key);
    };
  }, [open]);

  return (
    <div className="fleetmenu" ref={root}>
      <button
        type="button"
        className={on ? "on" : ""}
        aria-haspopup="menu"
        aria-expanded={open}
        onClick={() => setOpen((value) => !value)}
      >
        Fleet
        <svg className="caret" viewBox="0 0 10 6" aria-hidden="true">
          <path d="M1 1l4 4 4-4" fill="none" stroke="currentColor" strokeWidth="1.5" strokeLinecap="round" strokeLinejoin="round" />
        </svg>
      </button>
      {open ? (
        <div className="fleetmenu-list" role="menu" aria-label="Portfolios">
          <a role="menuitem" href={to.fleet} className={home ? "here" : ""} onClick={() => setOpen(false)}>
            <span className="fm-name">All portfolios</span>
          </a>
          {desks.map((p) => {
            const dayPct = p.equity - p.day_pnl !== 0 ? (p.day_pnl / (p.equity - p.day_pnl)) * 100 : 0;
            return (
              <a
                key={p.id}
                role="menuitem"
                href={to.desk(p.id)}
                className={p.id === current ? "here" : ""}
                aria-current={p.id === current ? "page" : undefined}
                onClick={() => setOpen(false)}
              >
                <span className="fm-name">{p.name}</span>
                <span className="fm-eq">{usd(p.equity, { compact: true })}</span>
                <span className={`fm-day ${sgn(p.day_pnl)}`}>{pct(dayPct)}</span>
              </a>
            );
          })}
        </div>
      ) : null}
    </div>
  );
}
