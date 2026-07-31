/** Rail mini-tile — port of b-common.js miniTile(). */

import type { PortfolioSummary } from "../../lib/types";
import type { DeskStatus } from "../lib/types";
import { pct, sgn, usd } from "../lib/format";
import { to } from "../router";

export default function MiniTile({
  summary,
  status,
  selected,
}: {
  summary: PortfolioSummary;
  status: DeskStatus | undefined;
  selected?: boolean;
}) {
  const equity = summary.equity;
  const dayPnl = summary.day_pnl;
  const dayPct = equity - dayPnl !== 0 ? (dayPnl / (equity - dayPnl)) * 100 : 0;
  const warnExc = (status?.exceptions ?? []).some((e) => !e.info);
  return (
    <a
      className={
        "minitile" + (status?.led === "warn" ? " attn" : "") + (selected ? " sel" : "")
      }
      href={to.desk(summary.id)}
      aria-label={`Focus ${summary.name}`}
    >
      <div className="mrow">
        <span className="tname">{summary.name.toUpperCase()}</span>
        <span className={"led " + (status?.led ?? "off")} aria-hidden="true"></span>
      </div>
      <div className="mrow">
        <span className="meq">{usd(equity, { compact: true })}</span>
        <span className={"mday " + sgn(dayPnl)}>{pct(dayPct)}</span>
        {status?.pending ? (
          <span className="mflag">{status.pending} PENDING</span>
        ) : warnExc ? (
          <span className="mflag">⚠</span>
        ) : null}
      </div>
      <div className="msub">
        {summary.num_positions} pos · {(summary.deployed_pct ?? 0).toFixed(0)}% deployed ·{" "}
        {usd(summary.cash, { compact: true })} cash
      </div>
    </a>
  );
}
