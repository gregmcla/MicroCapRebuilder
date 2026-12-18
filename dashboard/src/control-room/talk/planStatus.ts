/** Talk First: the one line a desk shows about its run plan, shared by the
 *  Classic desk (PlanStrip), Liquid Metal (DeskActionsRow) and the phone. */

import type { OperatorPlan, OperatorPlanDoc } from "../lib/types";
import { planStamp } from "../review/planReview";

export interface PlanLine {
  text: string;
  /** withdraw: the active plan; reuse: the last used or withdrawn plan. */
  action: "withdraw" | "reuse" | null;
  plan: OperatorPlan | null;
  kind: "active" | "reusable" | "error";
}

const count = (n: number, word: string) => (n === 0 ? `no ${word}s` : `${n} ${word}${n === 1 ? "" : "s"}`);

export function planLine(doc: OperatorPlanDoc | null | undefined): PlanLine | null {
  if (!doc) return null;
  if (doc.error) {
    return { kind: "error", action: null, plan: null, text: "The desk's plan could not be read, so the next Analyze will not be steered. Approving a new plan replaces it." };
  }
  if (doc.active) {
    const p = doc.active;
    const items = p.limits.length || p.goals.length ? `${count(p.limits.length, "limit")}, ${count(p.goals.length, "goal")}` : "notes only";
    return { kind: "active", action: "withdraw", plan: p, text: `A plan is waiting for the next Analyze: ${items}.` };
  }
  if (doc.reusable) {
    const p = doc.reusable;
    const r = p.retired;
    const text =
      r?.event === "withdrawn"
        ? `You withdrew your last plan${r.at ? ` on ${planStamp(r.at)}` : ""}.`
        : `Your last plan was used by the ${r?.at ? `${planStamp(r.at)} ` : ""}run.`;
    return { kind: "reusable", action: "reuse", plan: p, text };
  }
  return null;
}

/** The phone shows only that a plan is waiting; no actions there. */
export const PHONE_PLAN_LINE = "A plan is waiting for the next Analyze.";
