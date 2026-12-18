/** Classic Trade Review: the operator's plan and the PM's answer, shown above
 *  the thesis (Talk First). Renders nothing for a run with no plan. */

import type { OperatorPlanReview } from "../lib/types";
import { planHeading, planRows, type PlanRow } from "./planReview";

const STATUS_CLASS: Record<string, string> = { Followed: "pos", Done: "pos", "Not followed": "neg" };

export default function PlanResponse({ review }: { review: OperatorPlanReview | null | undefined }) {
  if (!review) return null;
  const rows = planRows(review);
  const written = rows.find((r): r is Extract<PlanRow, { kind: "written" }> => r.kind === "written");
  const steered = review.state === "steered";
  return (
    <section className="review-plan" aria-label="Your plan">
      <span className="microlabel">{planHeading(review)}</span>
      {rows.map((row, i) => {
        switch (row.kind) {
          case "notice":
          case "missing":
            return (
              <p key={i} className="review-plan-alert" role={row.kind === "missing" ? "status" : "alert"}>
                <b>{row.text}</b>
                {row.detail ? <span>{row.detail}</span> : null}
              </p>
            );
          case "departure":
          case "flag":
            return <p key={i} className="review-plan-line">{row.text}</p>;
          case "item":
            return (
              <div key={i} className="review-plan-item">
                <span className="review-plan-label">{row.label}</span>
                <span className="review-plan-text">“{row.text}”</span>
                <span className={`review-plan-status ${STATUS_CLASS[row.status] ?? ""}`}>{row.status}</span>
                {row.why ? <span className="review-plan-why">{row.why}</span> : null}
              </div>
            );
          default:
            return null;
        }
      })}
      {written ? (
        steered ? (
          <details className="review-plan-written">
            <summary>The plan as written</summary>
            <WrittenPlan row={written} />
          </details>
        ) : (
          <div className="review-plan-written">
            <WrittenPlan row={written} />
          </div>
        )
      ) : null}
    </section>
  );
}

function WrittenPlan({ row }: { row: Extract<PlanRow, { kind: "written" }> }) {
  return (
    <>
      {row.limits.length ? (
        <p><b>Limits</b>{row.limits.map((t, i) => <span key={i}>{i + 1}. “{t}”</span>)}</p>
      ) : null}
      {row.goals.length ? (
        <p><b>Goals</b>{row.goals.map((t, i) => <span key={i}>{i + 1}. “{t}”</span>)}</p>
      ) : null}
      {row.notes ? <p><b>Notes</b><span>“{row.notes}”</span></p> : null}
      <p className="review-plan-stamp">{row.stamp}</p>
    </>
  );
}
