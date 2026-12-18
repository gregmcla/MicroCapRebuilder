/** Talk First in Liquid Metal: the desk's plan line under the desk actions,
 *  in the lm-note style. Same words as Classic; buttons and summary in title case. */

import { useOperatorPlan, usePlanAction } from "../lib/hooks";
import { planOrigin } from "../review/planReview";
import { planLine, type PlanLine } from "../talk/planStatus";

export function PlanLineWorldView({ line, busy, error, onAction }: {
  line: PlanLine | null;
  busy: boolean;
  error: string | null;
  onAction(): void;
}) {
  if (!line) return null;
  const p = line.plan;
  return (
    <div className="lm-planline" aria-label="Run Plan">
      <div className="lm-note" style={{ marginTop: 10 }}>{line.text}</div>
      {line.action ? (
        <div className="lm-acts" style={{ marginTop: 6 }}>
          <button type="button" className="lm-btn sm" disabled={busy} onClick={onAction}>
            {line.action === "withdraw" ? (busy ? "Withdrawing…" : "Withdraw") : busy ? "Restoring…" : "Use It Again"}
          </button>
        </div>
      ) : null}
      {error ? <div className="lm-note neg" role="alert">{line.action === "withdraw" ? "The plan was not withdrawn" : "The plan was not restored"}: {error}</div> : null}
      {p ? (
        <details className="lm-dt">
          <summary>{line.kind === "active" ? "Show The Plan" : "Show The Last Plan"}</summary>
          <div className="lm-plan-written">
            {p.limits.length ? <p><i>Limits</i>{p.limits.map((l, i) => <span key={i}>{i + 1}. “{l.text}”</span>)}</p> : null}
            {p.goals.length ? <p><i>Goals</i>{p.goals.map((g, i) => <span key={i}>{i + 1}. “{g.text}”</span>)}</p> : null}
            {p.notes ? <p><i>Notes</i><span>“{p.notes}”</span></p> : null}
            <p className="stamp">{planOrigin(p)}</p>
          </div>
        </details>
      ) : null}
    </div>
  );
}

export default function PlanLineWorld({ pid }: { pid: string }) {
  const query = useOperatorPlan(pid);
  const act = usePlanAction(pid);
  const line = planLine(query.data);
  return (
    <PlanLineWorldView
      line={line}
      busy={act.isPending}
      error={act.isError ? (act.error as Error).message : null}
      onAction={() => {
        if (line?.action && line.plan) act.mutate({ action: line.action, planId: line.plan.plan_id });
      }}
    />
  );
}
