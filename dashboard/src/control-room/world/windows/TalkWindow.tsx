// Talk First in Liquid Metal: the same chat, plan card and calls as Classic's drawer (useTalk, talkModel).
import { useEffect, useRef, useState, type KeyboardEvent } from "react";
import { usePortfolioCommandActions } from "../../commands/usePortfolioCommandActions";
import PmText from "../../talk/PmText";
import { useTalk, type TalkActions, type TalkState } from "../../talk/useTalk";
import {
  ANALYZE_BUSY_LINE, APPROVED_LINE, NOTHING_TRADES, addItem, approveThenAnalyze, editablePlan, planErrors,
  planFromEditable, removeItem, setItem, type EditablePlan, type PlanList,
} from "../../talk/talkModel";
import type { TalkRecord } from "../../lib/types";

export const EMPTY_LINE_WORLD = "Ask about the next run. The PM has this desk's books and its last Analyze, as of the time above.";

const LISTS: Record<PlanList, { heading: string; one: string; add: string; hint: string }> = {
  limits: { heading: "Limits", one: "Limit", add: "Add A Limit", hint: "What the run must or must not do." },
  goals: { heading: "Goals", one: "Goal", add: "Add A Goal", hint: "What the run should attempt." },
};

export interface PlanCardWorldProps {
  value: EditablePlan;
  onChange(e: EditablePlan): void;
  onApprove(): void;
  onApproveAnalyze(): void;
  analyzing: boolean;
  approving: boolean;
  approveError: string | null;
}

export function PlanCardWorldView({ value, onChange, onApprove, onApproveAnalyze, analyzing, approving, approveError }: PlanCardWorldProps) {
  const errors = planErrors(value);
  const blocked = errors.length > 0 || approving;
  return (
    <section className="lm-plancard" aria-label="The PM's plan for the next run">
      <h3>The PM's Plan For The Next Run</h3>
      <p className="lm-lead">Edit anything before you approve. Approving replaces any plan already waiting.</p>
      {(Object.keys(LISTS) as PlanList[]).map((list) => {
        const w = LISTS[list];
        return (
          <div key={list} className="lm-sub">
            <h4>{w.heading}</h4>
            <p className="lm-note">{w.hint}</p>
            {value[list].length === 0 ? <p className="lm-note">None.</p> : null}
            {value[list].map((it, i) => (
              <div className="lm-planrow" key={`${list}-${i}`}>
                <label className="lm-fld">
                  <span>{w.one} {i + 1}</span>
                  <textarea className="lm-input" rows={2} value={it.text} onChange={(ev) => onChange(setItem(value, list, i, { text: ev.target.value }))} />
                </label>
                <label className="lm-fld">
                  <span>Tickers</span>
                  <input className="lm-input" type="text" value={it.tickers} placeholder="None" spellCheck={false}
                    onChange={(ev) => onChange(setItem(value, list, i, { tickers: ev.target.value }))} />
                </label>
                <button type="button" className="lm-btn sm" aria-label={`Remove ${w.one.toLowerCase()} ${i + 1}`} onClick={() => onChange(removeItem(value, list, i))}>Remove</button>
              </div>
            ))}
            <button type="button" className="lm-btn sm" onClick={() => onChange(addItem(value, list))}>{w.add}</button>
          </div>
        );
      })}
      <label className="lm-fld">
        <span>Notes</span>
        <textarea className="lm-input" rows={3} value={value.notes} onChange={(ev) => onChange({ ...value, notes: ev.target.value })} />
      </label>
      {errors.length ? (
        <div className="lm-planerr">{errors.map((e) => <p key={e} className="lm-note neg">{e}</p>)}</div>
      ) : null}
      {approveError ? <p className="lm-note neg" role="alert">The plan was not approved: {approveError}</p> : null}
      <div className="lm-acts">
        <button type="button" className="lm-btn pri approve" disabled={blocked} onClick={onApprove}>{approving ? "Approving…" : "Approve"}</button>
        <button type="button" className="lm-btn approve-analyze" disabled={blocked || analyzing} onClick={onApproveAnalyze}>Approve And Analyze</button>
      </div>
      {analyzing ? <p className="lm-note">{ANALYZE_BUSY_LINE}</p> : null}
    </section>
  );
}

function PlanCardWorld({ draft, onApprove, onApproveAnalyze, ...rest }: Omit<PlanCardWorldProps, "value" | "onChange" | "onApprove" | "onApproveAnalyze"> & {
  draft: TalkRecord;
  onApprove(e: EditablePlan): void;
  onApproveAnalyze(e: EditablePlan): void;
}) {
  const [value, setValue] = useState<EditablePlan>(() => editablePlan(draft.draft!));
  return <PlanCardWorldView {...rest} value={value} onChange={setValue} onApprove={() => onApprove(value)} onApproveAnalyze={() => onApproveAnalyze(value)} />;
}

export interface TalkWindowViewProps {
  name: string;
  state: TalkState;
  actions: TalkActions;
  analyzing: boolean;
  onApprove(e: EditablePlan, draftId: string): void;
  onApproveAnalyze(e: EditablePlan, draftId: string): void;
  onClose(): void;
}

export function TalkWindowView({ name, state: s, actions, analyzing, onApprove, onApproveAnalyze, onClose }: TalkWindowViewProps) {
  const logRef = useRef<HTMLDivElement>(null);
  const cardRef = useRef<HTMLDivElement>(null);
  const shown = s.items.length + (s.pendingText ? 1 : 0) + (s.running ? 1 : 0);
  useEffect(() => {
    const el = logRef.current;
    if (el) el.scrollTop = el.scrollHeight;
  }, [shown]);
  // A new plan draft opens at its heading, not at its buttons.
  const draftId = s.draft?.draft_id ?? null;
  useEffect(() => {
    const el = logRef.current;
    const card = cardRef.current;
    if (el && card && draftId) el.scrollTop += card.getBoundingClientRect().top - el.getBoundingClientRect().top - 8;
  }, [draftId]);
  const canSend = s.phase === "ready" && !s.running && !s.ceiling && s.text.trim().length > 0;
  const send = () => {
    if (canSend) actions.send();
  };
  const onKey = (ev: KeyboardEvent<HTMLTextAreaElement>) => {
    if (ev.key === "Enter" && (ev.metaKey || ev.ctrlKey)) {
      ev.preventDefault();
      send();
    }
  };
  return (
    <div className="lm-win lm-talk" role="dialog" aria-label={`Talk first with ${name}'s PM`}>
      <header>
        <div>
          <h2>Talk First</h2>
          <p className="lm-lead" style={{ margin: "2px 0 0" }}>
            With {name}'s PM. {s.asOf ?? "Opening the chat…"}{s.usage ? ` ${s.usage}.` : ""}
          </p>
        </div>
        <button type="button" className="lm-btn sm" onClick={onClose}>Close</button>
      </header>
      <div className="psub"><p className="lm-note" style={{ margin: 0 }}>{NOTHING_TRADES}</p></div>
      <div className="pscroll lm-talklog" ref={logRef} aria-live="polite">
        {s.phase === "failed" ? <p className="lm-warn"><b>The Chat Could Not Be Opened</b> {s.startError}</p> : null}
        {s.phase === "ready" && !s.items.length && !s.pendingText && !s.makingPlan && !s.error && !s.ceiling ? <p className="lm-empty">{EMPTY_LINE_WORLD}</p> : null}
        {s.items.map((it) =>
          it.kind === "you" ? (
            <div key={it.key} className="lm-tk you"><span className="who">You</span><p>{it.text}</p></div>
          ) : it.kind === "pm" ? (
            <div key={it.key} className="lm-tk pm">
              <span className="who">{name}'s PM</span>
              <PmText text={it.text} className="lm-quote" />
              {it.note ? <p className="lm-note">{it.note}</p> : null}
              {it.thinking ? (
                <details className="lm-dt">
                  <summary>How The PM Thought</summary>
                  <p className="lm-note">{it.thinking}</p>
                </details>
              ) : null}
            </div>
          ) : (
            <p key={it.key} className={`lm-note${it.tone === "warn" ? " neg" : ""}`}>{it.text}</p>
          ),
        )}
        {s.pendingText ? <div className="lm-tk you"><span className="who">You</span><p>{s.pendingText}</p></div> : null}
        {s.makingPlan ? <p className="lm-note">You asked the PM to make a plan.</p> : null}
        {s.running ? (
          <div className="lm-tk thinking">
            <span className="who">{s.makingPlan ? "The PM Is Writing The Plan" : "The PM Is Thinking"}</span>
            <p className="lm-note">{s.thinking || "Nothing to show yet."}</p>
          </div>
        ) : null}
        {s.draft ? (
          <div ref={cardRef} className="lm-plan-anchor">
            <PlanCardWorld key={s.draft.draft_id} draft={s.draft} analyzing={analyzing} approving={s.approving} approveError={s.approveError}
            onApprove={(e) => onApprove(e, s.draft!.draft_id!)} onApproveAnalyze={(e) => onApproveAnalyze(e, s.draft!.draft_id!)} />
          </div>
        ) : null}
        {s.approved ? <p className="lm-saved"><b>Plan Approved</b> {APPROVED_LINE.replace(/^Plan approved\. /, "")}</p> : null}
        {s.error ? <p className="lm-note neg" role="alert">{s.error}</p> : null}
        {s.ceiling ? <p className="lm-note neg" role="alert">{s.ceiling}</p> : null}
      </div>
      <div className="lm-foot lm-talkfoot">
        <textarea className="lm-input" aria-label="Message to the PM" rows={2} value={s.text} maxLength={4000} placeholder="Write to the PM"
          disabled={s.phase !== "ready" || !!s.ceiling} onChange={(ev) => actions.setText(ev.target.value)} onKeyDown={onKey} />
        <div className="lm-acts">
          <button type="button" className="lm-btn pri send" disabled={!canSend} onClick={send}>Send</button>
          <button type="button" className="lm-btn make-plan" disabled={s.phase !== "ready" || s.running || !s.items.length} onClick={actions.makePlan}>Make A Plan</button>
          <button type="button" className="lm-btn new-chat" disabled={s.running} onClick={actions.newChat}>Start A New Chat</button>
        </div>
      </div>
    </div>
  );
}

export default function TalkWindow({ pid, name, onClose }: { pid: string; name: string; onClose(): void }) {
  const { state, actions } = useTalk(pid);
  const commands = usePortfolioCommandActions(pid, name);
  const approve = (e: EditablePlan, draftId: string) => actions.approve(planFromEditable(e), draftId);
  return (
    <TalkWindowView
      name={name}
      state={state}
      actions={actions}
      analyzing={!!commands.analyzing}
      onClose={onClose}
      onApprove={(e, id) => {
        approve(e, id).catch((err: unknown) => console.warn("Talk First: the plan was not approved", err));
      }}
      onApproveAnalyze={(e, id) => {
        approveThenAnalyze(() => approve(e, id), () => commands.launchAnalysis("full"))
          .catch((err: unknown) => console.warn("Talk First: the plan was not approved, so Analyze did not start", err));
      }}
    />
  );
}
