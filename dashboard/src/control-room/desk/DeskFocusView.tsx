/** Portfolio focus — clicking any tile or rail entry focuses that portfolio.
 *  Data-driven for every portfolio in rotation: its book, its exceptions, its
 *  factor verdicts, its standing rule, its last cycle (spec §1). */

import { useEffect } from "react";
import {
  useAllPortfolios,
  useDecisionsRecent,
  useDeskState,
  useFactorEfficacy,
  useOverview,
  useStatusVector,
} from "../lib/hooks";
import { deskCodes } from "../lib/derive";
import { deskNotice, type DeskNotice } from "../lib/deskAvailability";
import FocusTile from "./FocusTile";
import JournalPane from "./JournalPane";
import DockQueue from "../dock/DockQueue";
import { to } from "../router";
import { DESK_HUES } from "../fleet/homeModel";
import "./desk-glass.css";

function DeskNoticeBody({ id, notice, registryLoaded }: { id: string; notice: DeskNotice; registryLoaded: boolean }) {
  // The registry answers a moment after the overview; until then the desk is not "unknown".
  if (!registryLoaded) {
    return <span style={{ color: "var(--ink-3)", fontFamily: "var(--mono)", fontSize: 11 }}>Loading the desk…</span>;
  }
  const kept = notice.state !== "unknown";
  return (
    <div role="status" style={{ display: "grid", gap: 8, maxWidth: 460, textAlign: "center", justifyItems: "center" }}>
      <b style={{ color: "var(--ink)", fontSize: 16 }}>{notice.title}</b>
      <span style={{ color: "var(--ink-2)", fontSize: 13, lineHeight: 1.5 }}>{notice.lead}</span>
      {kept ? (
        <span style={{ display: "flex", gap: 14, fontSize: 13 }}>
          <a href={to.history(id)}>History</a>
          <a href={to.watchlist(id)}>Watchlist</a>
          <a href={to.intelligence(id)}>Intelligence</a>
        </span>
      ) : null}
    </div>
  );
}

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
  const { data: registry } = useAllPortfolios();

  const inRotation = (overview?.portfolios ?? []).filter(
    (p) => p.status !== "retired" && p.status !== "paused",
  );
  const summary = (overview?.portfolios ?? []).find((p) => p.id === deskId);
  const codes = deskCodes(inRotation.map((p) => p.id));
  const statusById = new Map((vector?.desks ?? []).map((s) => [s.portfolio_id, s]));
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
            {overview && !summary ? (
              <DeskNoticeBody id={deskId} registryLoaded={!!registry} notice={deskNotice(deskId, registry?.portfolios)} />
            ) : (
              <span style={{ color: "var(--ink-3)", fontFamily: "var(--mono)", fontSize: 11 }}>Loading the book…</span>
            )}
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
      </main>
      {journal ? (
        <JournalPane deskId={deskId} deskName={summary.name} versionKey={journalVersion} />
      ) : (
        <DockQueue defaultCollapsed />
      )}
    </div>
  );
}
