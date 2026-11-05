/** A desk's Holdings tab: its value over time, the ledger, and the side column. */

import type { ReactNode } from "react";
import type { CSSProperties } from "react";
import type { PortfolioState, PortfolioSummary } from "../../lib/types";
import { Statusline } from "../fleet/DeskTile";
import { sessionFiguresOf } from "../lib/sessionFigures";
import type { DeskStatus } from "../lib/types";
import { to } from "../router";
import DeskChart from "./DeskChart";
import Ledger from "./Ledger";

export default function FocusTile({
  summary,
  state,
  status,
  hue,
  selectedTicker,
  side,
}: {
  summary: PortfolioSummary;
  state: PortfolioState;
  status: DeskStatus | undefined;
  hue: string;
  selectedTicker?: string | null;
  side: ReactNode;
}) {
  const id = summary.id;
  const figures = sessionFiguresOf({
    session: state.session ?? summary.session,
    equity: summary.equity,
    regular: state.regular_session_pnl ?? summary.day_pnl ?? 0,
    extended: state.extended_hours_pnl ?? 0,
    status: state.session_status,
  });
  const count = state.positions.length;
  return (
    <div className="hold" style={{ "--hue": hue } as CSSProperties}>
      <div className="hold-main">
        <div className="hold-chart">
          <h2 className="hold-label">Value Over Time</h2>
          <DeskChart pid={id} hue={hue} priorClose={summary.equity - (summary.day_pnl ?? 0)} />
        </div>
        {status?.exceptions?.length ? (
          <div className="statusline">
            <Statusline status={status} />
          </div>
        ) : null}
        <div className="h2row">
          <h2>Holdings</h2>
          <span className="q">
            {count} position{count === 1 ? "" : "s"}
          </span>
          <a className="dh-tbtn" href={to.manualTrade(id, "buy")}>
            Manual Trade
          </a>
        </div>
        <Ledger pid={id} state={state} figures={figures} selectedTicker={selectedTicker} />
      </div>
      <aside className="side">{side}</aside>
    </div>
  );
}
