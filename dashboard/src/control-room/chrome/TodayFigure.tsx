/** Today and after hours, always apart: percent first, then dollars, with the
 *  extended line quieter. One component so every screen agrees. */

import type { SessionFigures } from "../../lib/types";
import { pct, usd } from "../lib/format";
import { extendedLabel, moveTone, sessionLabel } from "../lib/sessionFigures";

export function TodayFigure({ figures: f, size }: { figures: SessionFigures; size: "hero" | "desk" | "row" }) {
  const ext = extendedLabel(f);
  const today = sessionLabel(f);
  const regTone = moveTone(f.regular_pct);
  const extTone = moveTone(f.extended_pct);
  if (size === "desk") {
    return (
      <>
        <div className="figc">
          <span className="l">{today}</span>
          <b className={regTone}>{pct(f.regular_pct)}</b>
          <em className={regTone}>{usd(f.regular_pnl, { sign: true })}</em>
        </div>
        {ext && (
          <div className="figc">
            <span className="l">{ext}</span>
            <b className={extTone}>{pct(f.extended_pct)}</b>
            <em className={extTone}>{usd(f.extended_pnl, { sign: true })}</em>
          </div>
        )}
      </>
    );
  }
  if (size === "row") {
    return (
      <div className="today-rows">
        <div className="cf">
          <span className="w">{today}</span>
          <span className={regTone}>{pct(f.regular_pct)}</span>
          <span className={regTone}>{usd(f.regular_pnl, { sign: true })}</span>
        </div>
        {ext && (
          <div className="cf x">
            <span className="w">{ext}</span>
            <span className={extTone}>{pct(f.extended_pct)}</span>
            <span className={extTone}>{usd(f.extended_pnl, { sign: true })}</span>
          </div>
        )}
      </div>
    );
  }
  return (
    <div className="tfig">
      <span className="l">{today}</span>
      <span className={`a ${regTone}`}>{pct(f.regular_pct)}</span>
      <span className={`b ${regTone}`}>{usd(f.regular_pnl, { sign: true })}</span>
      {ext && (
        <>
          <span className="l">{ext}</span>
          <span className={`x ${extTone}`}>{pct(f.extended_pct)}</span>
          <span className={`x ${extTone}`}>{usd(f.extended_pnl, { sign: true })}</span>
        </>
      )}
    </div>
  );
}
