/** "Go to": Fleet, every desk with its value and return, then the open desk's
 *  sections. Replaces both desk tab rows and the hidden desk switcher. */

import { pct, usd } from "../../lib/format";
import { to, type CrRoute } from "../../router";

interface NavDesk {
  id: string;
  name: string;
  equity: number;
  total_return_pct: number;
}

const SECTIONS: { key: string; label: string; path: (id: string) => string }[] = [
  { key: "positions", label: "Positions", path: (id) => to.desk(id) },
  { key: "journal", label: "Journal", path: (id) => to.journal(id) },
  { key: "watchlist", label: "Watchlist", path: (id) => to.watchlist(id) },
  { key: "history", label: "History", path: (id) => to.history(id) },
  { key: "intelligence", label: "Intelligence", path: (id) => to.intelligence(id) },
  { key: "operations", label: "Operations", path: (id) => to.operations(id) },
  { key: "settings", label: "Settings", path: (id) => to.settings(id) },
];

function currentDesk(route: CrRoute): string | null {
  if (route.view === "desk") return route.deskId;
  if (route.view === "operations" || route.view === "review") return route.pid;
  return null;
}

function currentSection(route: CrRoute): string {
  if (route.view === "operations") return "operations";
  if (route.view !== "desk") return "";
  return route.panel ?? route.workspace;
}

export default function NavigatorSheet({
  route,
  desks,
  go,
}: {
  route: CrRoute;
  desks: NavDesk[];
  go: (path: string) => void;
}) {
  const deskId = currentDesk(route);
  const desk = desks.find((d) => d.id === deskId);
  const section = currentSection(route);
  return (
    <nav className="phone-nav" aria-label="Go to">
      <h3 className="phone-sheet-title">Go to</h3>
      <button type="button" className={`phone-navrow${route.view === "fleet" ? " here" : ""}`} onClick={() => go(to.fleet)}>
        <b>Fleet</b>
      </button>
      {desks.map((d) => (
        <button key={d.id} type="button" className={`phone-navrow${d.id === deskId ? " here" : ""}`} onClick={() => go(to.desk(d.id))}>
          <b>{d.name}</b>
          <span className="mono">{usd(d.equity, { compact: true })}</span>
          <span className={`mono ${d.total_return_pct < 0 ? "neg" : "pos"}`}>{pct(d.total_return_pct, { dp: 1 })}</span>
        </button>
      ))}
      {desk ? (
        <>
          <h4 className="phone-sheet-sub">In {desk.name}</h4>
          {SECTIONS.map((s) => (
            <button key={s.key} type="button" className={`phone-navrow${s.key === section ? " here" : ""}`} onClick={() => go(s.path(desk.id))}>
              <b>{s.label}</b>
            </button>
          ))}
        </>
      ) : null}
    </nav>
  );
}
