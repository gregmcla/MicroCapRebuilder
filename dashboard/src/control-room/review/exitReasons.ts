/** Why a sell was proposed. Mirrors scripts/exit_reasons.py (a Python test keeps
 *  the ids, labels and order equal). A missing or unknown id reads "Reason not
 *  given": the sell is still shown, and nothing was checked against it. */

export const EXIT_REASON_LABELS: Record<string, string> = {
  stop_hit: "Stop hit",
  thesis_broken: "Thesis broken",
  lock_gains: "Trim to lock gains",
  make_room: "Make room for a buy",
  risk_flag: "Agreeing with a risk flag",
  mandate_drift: "No longer fits the mandate",
  sprint_close_out: "Sprint close-out",
  risk_layer: "Flagged by the risk layer",
};

export const REASON_NOT_GIVEN = "Reason not given";

export function exitReasonLabel(reason: string | null | undefined): string {
  return (reason && EXIT_REASON_LABELS[reason]) || REASON_NOT_GIVEN;
}
