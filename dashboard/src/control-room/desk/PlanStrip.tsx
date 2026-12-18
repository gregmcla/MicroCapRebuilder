/** Talk First on the Classic desk: one line when a plan is waiting (with
 *  Withdraw and the plan itself behind a disclosure), or when the last plan
 *  can be used again. Nothing when there is neither. */

import { useOperatorPlan, usePlanAction } from "../lib/hooks";
import type { OperatorPlan } from "../lib/types";
import { planOrigin } from "../review/planReview";
import { planLine, type PlanLine } from "../talk/planStatus";

export function PlanQuote({ plan }: { plan: OperatorPlan }) {
  return (
    <div className="plan-quote">
      {plan.limits.length ? (
        <p><b>Limits</b>{plan.limits.map((l, i) => <span key={i}>{i + 1}. “{l.text}”</span>)}</p>
      ) : null}
      {plan.goals.length ? (
        <p><b>Goals</b>{plan.goals.map((g, i) => <span key={i}>{i + 1}. “{g.text}”</span>)}</p>
      ) : null}
      {plan.notes ? <p><b>Notes</b><span>“{plan.notes}”</span></p> : null}
      <p className="plan-quote-stamp">{planOrigin(plan)}</p>
    </div>
  );
}

export function PlanStripView({ line, busy, error, onAction }: {
  line: PlanLine | null;
  busy: boolean;
  error: string | null;
  onAction(): void;
}) {
  if (!line) return null;
  return (
    <section className="plan-strip" aria-label="Run plan">
      <div className="plan-strip-head">
        <span className="plan-strip-text">{line.text}</span>
        {line.action ? (
          <button type="button" disabled={busy} onClick={onAction}>
            {line.action === "withdraw" ? (busy ? "Withdrawing…" : "Withdraw") : busy ? "Restoring…" : "Use it again"}
          </button>
        ) : null}
      </div>
      {error ? <p className="plan-strip-error" role="alert">{line.action === "withdraw" ? "Not withdrawn" : "Not restored"}: {error}</p> : null}
      {line.plan ? (
        <details className="quiet plan-strip-plan">
          <summary>{line.kind === "active" ? "Show the plan" : "Show the last plan"}</summary>
          <PlanQuote plan={line.plan} />
        </details>
      ) : null}
    </section>
  );
}

export default function PlanStrip({ pid }: { pid: string }) {
  const query = useOperatorPlan(pid);
  const act = usePlanAction(pid);
  const line = planLine(query.data);
  return (
    <PlanStripView
      line={line}
      busy={act.isPending}
      error={act.isError ? (act.error as Error).message : null}
      onAction={() => {
        if (line?.action && line.plan) act.mutate({ action: line.action, planId: line.plan.plan_id });
      }}
    />
  );
}
