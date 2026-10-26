/** Portfolio focus — clicking any tile or rail entry focuses that portfolio.
 *  Data-driven for every portfolio in rotation: its book, its exceptions, its
 *  factor verdicts, its standing rule, its last cycle (spec §1). */

import { useEffect } from "react";
import {
  useDecisionsRecent,
  useDeskState,
  useFactorEfficacy,
  useOverview,
  useStatusVector,
} from "../lib/hooks";
import { deskCodes } from "../lib/derive";
import FocusTile from "./FocusTile";
import MiniTile from "../fleet/MiniTile";
import JournalPane from "./JournalPane";
import DockQueue from "../dock/DockQueue";
import { to } from "../router";
import { DESK_HUES } from "../fleet/homeModel";
import "./desk-glass.css";

export default function DeskFocusView({
  deskId,
  journal,
  keyboardNavigation = true,
  selectedTicker = null,
  journalVersion = null,
}: {
  deskId: string;
  journal: boolean;
  keyboardNavigation?: boolean;
  selectedTicker?: string | null;
  journalVersion?: string | null;
}) {
  const { data: overview } = useOverview();
  const { data: vector } = useStatusVector();
  const { data: state } = useDeskState(deskId);
  const { data: efficacy } = useFactorEfficacy(deskId);
  const { data: recent } = useDecisionsRecent(deskId);

  const inRotation = (overview?.portfolios ?? []).filter(
    (p) => p.status !== "retired" && p.status !== "paused",
  );
  const summary = (overview?.portfolios ?? []).find((p) => p.id === deskId);
  const codes = deskCodes(inRotation.map((p) => p.id));
  const statusById = new Map((vector?.desks ?? []).map((s) => [s.portfolio_id, s]));
  const others = inRotation.filter((p) => p.id !== deskId);
  const lastCycle = Array.isArray(recent) && recent.length ? recent[0] : undefined;
  // Same identity hue per registry slot as Home, so a desk keeps its color.
  const hueOf = (pid: string) =>
    DESK_HUES[Math.max(0, inRotation.findIndex((p) => p.id === pid)) % DESK_HUES.length];

  /* J opens the journal reading pane; Esc closes it (spec §1 keyboard map) */
  useEffect(() => {
    if (!keyboardNavigation) return;
    const onKey = (e: KeyboardEvent) => {
      const target = e.target as HTMLElement | null;
      if (target && (target.tagName === "INPUT" || target.tagName === "TEXTAREA")) return;
      if (e.key === "Escape") {
        window.location.hash = journal ? to.desk(deskId) : to.fleet;
      }
      if ((e.key === "j" || e.key === "J") && !journal) {
        window.location.hash = to.journal(deskId);
      }
    };
    document.addEventListener("keydown", onKey);
    return () => document.removeEventListener("keydown", onKey);
  }, [deskId, journal, keyboardNavigation]);

  /* reading mode dims the console behind the pane (prototype body class) */
  useEffect(() => {
    const root = document.querySelector(".cr-root");
    if (!root) return;
    if (journal) root.classList.add("reading-mode");
    else root.classList.remove("reading-mode");
    return () => root.classList.remove("reading-mode");
  }, [journal]);

  if (!summary || !state) {
    return (
      <div className="frame">
        <main className="deskfield grid-focus" aria-label="Portfolio focus">
          <div className="tile focus" style={{ alignItems: "center", justifyContent: "center" }}>
            <span style={{ color: "var(--ink-3)", fontFamily: "var(--mono)", fontSize: 11, letterSpacing: "0.1em" }}>
              {overview && !summary ? `UNKNOWN PORTFOLIO — ${deskId}` : "LOADING THE BOOK…"}
            </span>
          </div>
        </main>
        <DockQueue defaultCollapsed />
      </div>
    );
  }

  return (
    <div className="frame">
      <main className="deskfield grid-focus" aria-label={`Portfolio focus — ${summary.name}`}>
        <FocusTile
          summary={summary}
          state={state}
          status={statusById.get(deskId)}
          code={codes[deskId] ?? ""}
          efficacy={efficacy}
          lastCycle={lastCycle}
          totalTrades={state.transactions?.length ?? null}
          selectedTicker={selectedTicker}
          hue={hueOf(deskId)}
        />
        <div className="fleetrail">
          {others.map((p) => (
            <MiniTile key={p.id} summary={p} status={statusById.get(p.id)} hue={hueOf(p.id)} />
          ))}
        </div>
      </main>
      {journal ? (
        <JournalPane deskId={deskId} deskName={summary.name} versionKey={journalVersion} />
      ) : (
        <DockQueue defaultCollapsed />
      )}
    </div>
  );
}
