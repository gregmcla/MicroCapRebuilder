import type { PreviewResult } from "../lib/types";
import { num, usd } from "../lib/format";

const LABELS: Record<string, string> = {
  MAX_INVESTED_PCT: "maximum invested percentage",
  MIN_CASH_PCT: "minimum cash reserve",
  INSUFFICIENT_CASH: "insufficient cash",
  MAX_POSITION_PCT: "maximum position size",
  MAX_LOSS_AT_STOP_PCT: "maximum loss at stop",
  MAX_POSITIONS: "maximum position count",
};

export default function FeasibilityDetails({ preview }: { preview: PreviewResult | null }) {
  const blocked = preview?.decisions.filter(
    (d) => d.action_type === "BUY" && d.outcome !== "ACCEPT",
  ) ?? [];
  return (
    <>
      {preview && preview.shortfall > 0 ? (
        <p>Selected buys exceed available cash plus selected sell proceeds by {usd(preview.shortfall)}.</p>
      ) : null}
      {blocked.map((d) => (
        <p key={d.proposal_id}>
          <b>{d.ticker}</b>: {num(d.requested_shares)} shares requested; {num(d.authorized_shares)} permitted.
          {" "}Limit: {d.reason_codes.map((c) => LABELS[c] ?? c.replaceAll("_", " ").toLowerCase()).join(", ") || "portfolio constraint"}.
        </p>
      ))}
      {!blocked.length ? <p>The selected batch needs a successful sizing check before execution can be armed.</p> : null}
    </>
  );
}
