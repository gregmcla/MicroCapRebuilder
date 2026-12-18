/** Liquid Metal Trade Review: the operator's plan and the PM's answer, shown
 *  above the thesis (Talk First). Same rows as Classic; headings, labels and
 *  statuses in title case, sentences as written. Nothing for a run with no plan. */

import type { OperatorPlanReview } from "../lib/types";
import { planHeading, planRows, type PlanRow } from "../review/planReview";
import { titleWords } from "./sections/text";

const STATUS_CLASS: Record<string, string> = { Followed: "pos", Done: "pos", "Not followed": "neg" };

export default function PlanResponseWorld({ review }: { review: OperatorPlanReview | null | undefined }) {
  if (!review) return null;
  const rows = planRows(review);
  const written = rows.find((r): r is Extract<PlanRow, { kind: "written" }> => r.kind === "written");
  const steered = review.state === "steered";
  return (
    <section className="lm-plan" aria-label="Your Plan">
      <h3>{titleWords(planHeading(review))}</h3>
      {rows.map((row, i) => {
        switch (row.kind) {
          case "notice":
          case "missing":
            return (
              <p key={i} className="lm-warn" role={row.kind === "missing" ? "status" : "alert"}>
                <b>{row.text}</b>
                {row.detail ?? null}
              </p>
            );
          case "departure":
          case "flag":
            return <p key={i} className="lm-plan-line">{row.text}</p>;
          case "item":
            return (
              <div key={i} className="lm-plan-item">
                <div className="t">
                  <i>{row.label}</i>
                  <span>“{row.text}”</span>
                  <em className={STATUS_CLASS[row.status] ?? ""}>{titleWords(row.status)}</em>
                </div>
                {row.why ? <p>{row.why}</p> : null}
              </div>
            );
          default:
            return null;
        }
      })}
      {written ? (
        steered ? (
          <details className="lm-dt">
            <summary>The Plan As Written</summary>
            <WrittenPlan row={written} />
          </details>
        ) : (
          <WrittenPlan row={written} />
        )
      ) : null}
    </section>
  );
}

function WrittenPlan({ row }: { row: Extract<PlanRow, { kind: "written" }> }) {
  return (
    <div className="lm-plan-written">
      {row.limits.length ? (
        <p><i>Limits</i>{row.limits.map((t, i) => <span key={i}>{i + 1}. “{t}”</span>)}</p>
      ) : null}
      {row.goals.length ? (
        <p><i>Goals</i>{row.goals.map((t, i) => <span key={i}>{i + 1}. “{t}”</span>)}</p>
      ) : null}
      {row.notes ? <p><i>Notes</i><span>“{row.notes}”</span></p> : null}
      <p className="stamp">{row.stamp}</p>
    </div>
  );
}
