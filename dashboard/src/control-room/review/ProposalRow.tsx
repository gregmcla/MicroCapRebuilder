/** One proposed trade — compact single line + expandable rationale (spec §3).
 *  Tri-state: Approve / Undecided / Reject; reject requires a reason.
 *  Pass is a fourth answer: not executed, no reason, and the PM is never told. */

import type { ReviewedAction } from "../lib/types";
import { num, usd } from "../lib/format";
import { REASONS, reasonLabel, type ReviewAction, type RowDecision } from "./state";
import { exitReasonLabel } from "./exitReasons";
import { play } from "../../lib/sounds";
import RangeBar from "../phone/RangeBar";

export default function ProposalRow({
  r,
  row,
  locked,
  dependent,
  fundCut,
  expanded,
  onToggleWhy,
  dispatch,
  phone = false,
  planFlags = [],
}: {
  r: ReviewedAction;
  row: RowDecision | undefined;
  locked: boolean;
  dependent: boolean;
  fundCut: boolean;
  expanded: boolean;
  onToggleWhy: () => void;
  dispatch: (a: ReviewAction) => void;
  phone?: boolean;
  /** Talk First: plain lines when this trade names a ticker a plan limit is about. */
  planFlags?: string[];
}) {
  const o = r.original;
  const id = o.proposal_id;
  const isBuy = o.action_type === "BUY";
  const d = row?.decision ?? null;
  const shares = r.modified_shares ?? o.shares;
  const stop = r.modified_stop ?? o.stop_loss;
  const target = r.modified_target ?? o.take_profit;
  const stateClass =
    "proprow" +
    (d === "accept" && !dependent ? " is-accept" : "") +
    (d === "reject" && !fundCut ? " is-reject" : "") +
    (d === "pass" ? " is-pass" : "") +
    (dependent ? " dep-buy" : "") +
    (fundCut ? " fund-cut" : "");
  const decide = (decision: "accept" | "reject" | "pass") => {
    // Tapping the chosen answer again returns the line to undecided.
    const next = d === decision ? null : decision;
    play(next === "accept" ? "approve" : next === "reject" ? "reject" : "controlClick");
    dispatch({ type: "decide", id, decision: next });
  };

  if (phone) {
    return (
      <div className={`${stateClass} phone-prop`}>
        <div className="pp1">
          <span>
            <span className="pv">{isBuy ? "Buy" : "Sell"}</span> <span className="phone-tk">{o.ticker}</span>
          </span>
          <span className="mono">{usd(shares * o.price)}</span>
        </div>
        <div className="pp2 mono">
          {num(shares)} at {usd(o.price, { cents: true })}
          {isBuy ? "" : ` · ${exitReasonLabel(r.exit_reason)}`}
        </div>
        {dependent ? <div className="pp-warn">Size or constraint limit</div> : null}
        {fundCut ? <div className="pp-warn">Funding removed</div> : null}
        {planFlags.map((t) => <div key={t} className="planflag">{t}</div>)}
        {isBuy && stop != null && target != null && o.price > 0 ? (
          <RangeBar
            stopPct={(stop / o.price - 1) * 100}
            targetPct={(target / o.price - 1) * 100}
            trailing={stop < o.price ? `${((target - o.price) / (o.price - stop)).toFixed(1)}:1` : ""}
          />
        ) : null}
        {expanded ? <p className="pp-why">{r.ai_reasoning || "No stored rationale for this line."}</p> : null}
        <div className="pp-dec">
          <span className="pp-left">
            <span className={`pp-state${d ? " set" : ""}`}>{d === "accept" ? "Approved" : d === "reject" ? "Rejected" : d === "pass" ? "Passed" : "Undecided"}</span>
            <button type="button" className="pp-whybtn" onClick={onToggleWhy} aria-expanded={expanded}>
              {expanded ? "Hide why" : "Why ›"}
            </button>
          </span>
          <span className="pp-btns" role="group" aria-label={`Decision for ${o.ticker}`}>
            <button type="button" className={d === "accept" ? "sel" : ""} aria-pressed={d === "accept"} disabled={locked} onClick={() => decide("accept")}>
              Approve
            </button>
            <button type="button" className={d === "pass" ? "sel" : ""} aria-pressed={d === "pass"} disabled={locked} onClick={() => decide("pass")}>
              Pass
            </button>
            <button type="button" className={d === "reject" ? "sel" : ""} aria-pressed={d === "reject"} disabled={locked} onClick={() => decide("reject")}>
              Reject
            </button>
          </span>
        </div>
        {d === "reject" ? (
          <div className="reasonrow">
            {REASONS.map((reason) => (
              <button
                key={reason}
                className={"rchip" + (row?.reason_code === reason ? " on" : "")}
                disabled={locked}
                onClick={() => dispatch({ type: "reason", id, reason })}
              >
                {reasonLabel(reason)}
              </button>
            ))}
            <input
              type="text"
              placeholder="Optional note to the PM"
              defaultValue={row?.note ?? ""}
              disabled={locked}
              onChange={(e) => dispatch({ type: "note", id, note: e.target.value })}
            />
          </div>
        ) : null}
      </div>
    );
  }

  return (
    <div className={stateClass}>
      <div className="prtop">
        <span className={"act " + (isBuy ? "b" : "s")}>{o.action_type}</span>
        <span style={{ minWidth: 0, display: "flex", gap: 9, alignItems: "baseline", overflow: "hidden" }}>
          <span className="pk">{o.ticker}</span>
          <span className="pd">
            {num(shares)} @ {usd(o.price, { cents: true })}
            {isBuy ? "" : ` · ${exitReasonLabel(r.exit_reason)}`}
          </span>
          {dependent ? <span className="deptag">⚠ SIZE / CONSTRAINT LIMIT</span> : null}
          {fundCut ? <span className="fundtag">✕ FUNDING REMOVED</span> : null}
        </span>
        <span className="pn">{usd(shares * o.price, { compact: true })}</span>
        <span style={{ display: "flex", gap: 6, alignItems: "center" }}>
          <button
            className={"whybtn" + (expanded ? " open" : "")}
            onClick={onToggleWhy}
            aria-expanded={expanded}
          >
            why{expanded ? " ▾" : " ▸"}
          </button>
          <span className="tri" role="radiogroup" aria-label={`Decision for ${o.ticker}`}>
            <button
              className={d === "accept" ? "on-accept" : ""}
              role="radio"
              aria-checked={d === "accept"}
              disabled={locked}
              onClick={() => {
                play("approve");
                dispatch({ type: "decide", id, decision: "accept" });
              }}
            >
              ✓{d === "accept" ? " Approve" : ""}
            </button>
            <button
              className={!d ? "on-undecided" : ""}
              role="radio"
              aria-checked={!d}
              disabled={locked}
              onClick={() => {
                play("controlClick");
                dispatch({ type: "decide", id, decision: null });
              }}
            >
              —{!d ? " Undecided" : ""}
            </button>
            <button
              className={"pass-btn" + (d === "pass" ? " on-pass" : "")}
              role="radio"
              aria-checked={d === "pass"}
              title="Pass: not executed, and the PM is not told"
              disabled={locked}
              onClick={() => {
                play("controlClick");
                dispatch({ type: "decide", id, decision: "pass" });
              }}
            >
              Pass
            </button>
            <button
              className={d === "reject" ? "on-reject" : ""}
              role="radio"
              aria-checked={d === "reject"}
              disabled={locked}
              onClick={() => {
                play("reject");
                dispatch({ type: "decide", id, decision: "reject" });
              }}
            >
              ✕{d === "reject" ? " Reject" : ""}
            </button>
          </span>
        </span>
      </div>
      {planFlags.map((t) => <span key={t} className="planflag">{t}</span>)}
      {expanded ? (
        <div className="whypanel">
          {isBuy && stop != null && target != null ? (
            <span className="terms">
              stop {usd(stop, { cents: true })} → target {usd(target, { cents: true })} · proposal{" "}
              {id.slice(0, 10)}…
            </span>
          ) : (
            <span className="terms">proposal {id.slice(0, 10)}…</span>
          )}
          {r.ai_reasoning || "No stored rationale for this line."}
        </div>
      ) : null}
      {d === "reject" ? (
        <div className="reasonrow">
          <span className="rlabel">Why —</span>
          {REASONS.map((reason) => (
            <button
              key={reason}
              className={"rchip" + (row?.reason_code === reason ? " on" : "")}
              disabled={locked}
              onClick={() => dispatch({ type: "reason", id, reason })}
            >
              {reasonLabel(reason)}
            </button>
          ))}
          <input
            type="text"
            placeholder="optional note to the PM…"
            defaultValue={row?.note ?? ""}
            disabled={locked}
            onChange={(e) => dispatch({ type: "note", id, note: e.target.value })}
          />
        </div>
      ) : null}
    </div>
  );
}
