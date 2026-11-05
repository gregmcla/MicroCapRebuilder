/** The Holdings tab's data: its book, status, factor verdicts and last cycle. */

import type { ReactNode } from "react";
import { DESK_HUES } from "../fleet/homeModel";
import { useDecisionsRecent, useDeskState, useFactorEfficacy, useOverview, useStatusVector } from "../lib/hooks";
import { stripDesks } from "../phone/places";
import FocusTile from "./FocusTile";
import SideColumn from "./SideColumn";
import "./desk-glass.css";

export default function DeskFocusView({
  deskId,
  selectedTicker = null,
  side = null,
}: {
  deskId: string;
  selectedTicker?: string | null;
  /** A holding or a trade ticket, in place of the usual side column. */
  side?: ReactNode;
}) {
  const { data: overview } = useOverview();
  const { data: vector } = useStatusVector();
  const { data: state } = useDeskState(deskId);
  const { data: efficacy } = useFactorEfficacy(deskId);
  const { data: recent } = useDecisionsRecent(deskId);
  const inRotation = stripDesks(overview?.portfolios ?? []);
  const summary = (overview?.portfolios ?? []).find((p) => p.id === deskId);
  const lastCycle = Array.isArray(recent) && recent.length ? recent[0] : undefined;
  // Same identity hue per registry slot as Home, so a desk keeps its color.
  const hue = DESK_HUES[Math.max(0, inRotation.findIndex((p) => p.id === deskId)) % DESK_HUES.length];

  if (!summary || !state) {
    return <div className="page-note">{overview && !summary ? `Unknown portfolio: ${deskId}` : "Loading the book…"}</div>;
  }
  return (
    <FocusTile
      summary={summary}
      state={state}
      status={(vector?.desks ?? []).find((s) => s.portfolio_id === deskId)}
      hue={hue}
      selectedTicker={selectedTicker}
      side={side ?? <SideColumn pid={deskId} state={state} efficacy={efficacy} lastCycle={lastCycle} />}
    />
  );
}
