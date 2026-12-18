/** Classic: the PM's drafted plan, editable, with Approve and Approve and
 *  Analyze. Approving replaces any plan already waiting; the plan steers the
 *  next Analyze only. */

import { useState } from "react";
import type { TalkRecord } from "../lib/types";
import {
  ANALYZE_BUSY_LINE, addItem, editablePlan, planErrors, removeItem, setItem,
  type EditablePlan, type PlanList,
} from "./talkModel";

export interface PlanCardProps {
  value: EditablePlan;
  onChange(e: EditablePlan): void;
  onApprove(): void;
  onApproveAnalyze(): void;
  analyzing: boolean;
  approving: boolean;
  approveError: string | null;
}

const LIST_WORDS: Record<PlanList, { heading: string; one: string; add: string; hint: string }> = {
  limits: { heading: "Limits", one: "Limit", add: "Add a limit", hint: "What the run must or must not do." },
  goals: { heading: "Goals", one: "Goal", add: "Add a goal", hint: "What the run should attempt." },
};

function ItemList({ list, value, onChange }: { list: PlanList; value: EditablePlan; onChange(e: EditablePlan): void }) {
  const w = LIST_WORDS[list];
  return (
    <fieldset className="plan-card-list">
      <legend>{w.heading}</legend>
      <p className="plan-card-hint">{w.hint}</p>
      {value[list].length === 0 ? <p className="plan-card-none">None.</p> : null}
      {value[list].map((it, i) => (
        <div className="plan-card-item" key={`${list}-${i}`}>
          <label className="plan-card-text">
            <span>{w.one} {i + 1}</span>
            <textarea rows={2} value={it.text} onChange={(ev) => onChange(setItem(value, list, i, { text: ev.target.value }))} />
          </label>
          <label className="plan-card-tickers">
            <span>Tickers</span>
            <input type="text" value={it.tickers} placeholder="None" spellCheck={false}
              onChange={(ev) => onChange(setItem(value, list, i, { tickers: ev.target.value }))} />
          </label>
          <button type="button" className="plan-card-remove" onClick={() => onChange(removeItem(value, list, i))}
            aria-label={`Remove ${w.one.toLowerCase()} ${i + 1}`}>Remove</button>
        </div>
      ))}
      <button type="button" className="plan-card-add" onClick={() => onChange(addItem(value, list))}>{w.add}</button>
    </fieldset>
  );
}

export function PlanCardView({ value, onChange, onApprove, onApproveAnalyze, analyzing, approving, approveError }: PlanCardProps) {
  const errors = planErrors(value);
  const blocked = errors.length > 0 || approving;
  return (
    <section className="plan-card" aria-label="The PM's plan for the next run">
      <h3>The PM's plan for the next run</h3>
      <p className="plan-card-lead">Edit anything before you approve. Approving replaces any plan already waiting.</p>
      <ItemList list="limits" value={value} onChange={onChange} />
      <ItemList list="goals" value={value} onChange={onChange} />
      <label className="plan-card-notes">
        <span>Notes</span>
        <textarea rows={3} value={value.notes} onChange={(ev) => onChange({ ...value, notes: ev.target.value })} />
      </label>
      {errors.length ? (
        <ul className="plan-card-errors">
          {errors.map((e) => <li key={e}>{e}</li>)}
        </ul>
      ) : null}
      {approveError ? <p className="plan-card-errors" role="alert">The plan was not approved: {approveError}</p> : null}
      <div className="plan-card-acts">
        <button type="button" className="approve" disabled={blocked} onClick={onApprove}>
          {approving ? "Approving…" : "Approve"}
        </button>
        <button type="button" className="approve-analyze" disabled={blocked || analyzing} onClick={onApproveAnalyze}>
          Approve and Analyze
        </button>
      </div>
      {analyzing ? <p className="plan-card-hint">{ANALYZE_BUSY_LINE}</p> : null}
    </section>
  );
}

export default function PlanCard({ draft, ...rest }: Omit<PlanCardProps, "value" | "onChange" | "onApprove" | "onApproveAnalyze"> & {
  draft: TalkRecord;
  onApprove(e: EditablePlan): void;
  onApproveAnalyze(e: EditablePlan): void;
}) {
  const [value, setValue] = useState<EditablePlan>(() => editablePlan(draft.draft!));
  return (
    <PlanCardView {...rest} value={value} onChange={setValue}
      onApprove={() => rest.onApprove(value)} onApproveAnalyze={() => rest.onApproveAnalyze(value)} />
  );
}
