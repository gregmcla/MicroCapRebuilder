/** One proposed trade — compact single line + expandable rationale (spec §3).
 *  Tri-state: Approve / Undecided / Reject; reject requires a reason. */

import type { ReviewedAction } from "../lib/types";
import { num, usd } from "../lib/format";
import { REASONS, reasonLabel, type ReviewAction, type RowDecision } from "./state";
import { play } from "../../lib/sounds";

export default function ProposalRow({
  r,
  row,
  locked,
  dependent,
  fundCut,
  expanded,
  onToggleWhy,
  dispatch,
}: {
  r: ReviewedAction;
  row: RowDecision | undefined;
  locked: boolean;
  dependent: boolean;
  fundCut: boolean;
  expanded: boolean;
  onToggleWhy: () => void;
  dispatch: (a: ReviewAction) => void;
}) {
  const o = r.original;
  const id = o.proposal_id;
  const isBuy = o.action_type === "BUY";
  const d = row?.decision ?? null;
  const shares = r.modified_shares ?? o.shares;
  const stop = r.modified_stop ?? o.stop_loss;
  const target = r.modified_target ?? o.take_profit;

  return (
    <div
      className={
        "proprow" +
        (d === "accept" && !dependent ? " is-accept" : "") +
        (d === "reject" && !fundCut ? " is-reject" : "") +
        (dependent ? " dep-buy" : "") +
        (fundCut ? " fund-cut" : "")
      }
    >
      <div className="prtop">
        <span className={"act " + (isBuy ? "b" : "s")}>{o.action_type}</span>
        <span style={{ minWidth: 0, display: "flex", gap: 9, alignItems: "baseline", overflow: "hidden" }}>
          <span className="pk">{o.ticker}</span>
          <span className="pd">
            {num(shares)} @ {usd(o.price, { cents: true })}
          </span>
          {dependent ? <span className="deptag">⚠ DEPENDS ON REJECTED FUNDING</span> : null}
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
