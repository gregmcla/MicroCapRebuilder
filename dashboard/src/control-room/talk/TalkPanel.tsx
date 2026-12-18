/** Classic: Talk first, a drawer beside the desk. Greg talks with the desk's
 *  PM, asks it to make a plan, edits and approves it. Nothing here trades or
 *  changes settings; an approved plan steers the next Analyze only. */

import { useEffect, useRef, type KeyboardEvent } from "react";
import ContextDrawer from "../shell/ContextDrawer";
import { to } from "../router";
import { usePortfolioCommandActions } from "../commands/usePortfolioCommandActions";
import PlanCard from "./PlanCard";
import PmText from "./PmText";
import { useTalk, type TalkActions, type TalkState } from "./useTalk";
import { APPROVED_LINE, NOTHING_TRADES, approveThenAnalyze, planFromEditable, type EditablePlan } from "./talkModel";

export const EMPTY_LINE = "Ask about the next run. The PM has this desk's books and its last Analyze, as of the time above.";

export interface TalkPanelViewProps {
  name: string;
  state: TalkState;
  actions: TalkActions;
  analyzing: boolean;
  onApproveAnalyze(e: EditablePlan, draftId: string): void;
  onApprove(e: EditablePlan, draftId: string): void;
}

export function TalkPanelView({ name, state: s, actions, analyzing, onApprove, onApproveAnalyze }: TalkPanelViewProps) {
  const logRef = useRef<HTMLDivElement>(null);
  // Follow new messages to the bottom; the thinking text alone does not move the log.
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
    <div className="talk">
      <div className="talk-head">
        <p className="talk-meta">
          {s.asOf ?? "Opening the chat…"}
          {s.usage ? <span> {s.usage}.</span> : null}
        </p>
        <p className="talk-lead">{NOTHING_TRADES}</p>
      </div>

      <div className="talk-log" ref={logRef} aria-live="polite">
        {s.phase === "failed" ? <p className="talk-notice warn">The chat could not be opened: {s.startError}</p> : null}
        {s.phase === "ready" && !s.items.length && !s.pendingText && !s.makingPlan && !s.error && !s.ceiling ? <p className="talk-empty">{EMPTY_LINE}</p> : null}
        {s.items.map((it) =>
          it.kind === "you" ? (
            <div key={it.key} className="talk-you"><span className="who">You</span><p>{it.text}</p></div>
          ) : it.kind === "pm" ? (
            <div key={it.key} className="talk-pm">
              <span className="who">{name}'s PM</span>
              <PmText text={it.text} className="talk-pm-text" />
              {it.note ? <p className="talk-note">{it.note}</p> : null}
              {it.thinking ? (
                <details className="talk-thought">
                  <summary>How the PM thought</summary>
                  <p>{it.thinking}</p>
                </details>
              ) : null}
            </div>
          ) : (
            <p key={it.key} className={`talk-notice${it.tone === "warn" ? " warn" : ""}`}>{it.text}</p>
          ),
        )}
        {s.pendingText ? <div className="talk-you"><span className="who">You</span><p>{s.pendingText}</p></div> : null}
        {s.makingPlan ? <p className="talk-notice">You asked the PM to make a plan.</p> : null}
        {s.running ? (
          <div className="talk-thinking">
            <span className="who">{s.makingPlan ? "The PM is writing the plan" : "The PM is thinking"}</span>
            <p>{s.thinking || "Nothing to show yet."}</p>
          </div>
        ) : null}
        {s.draft ? (
          <div ref={cardRef} className="talk-plan-anchor">
            <PlanCard key={s.draft.draft_id} draft={s.draft} analyzing={analyzing} approving={s.approving} approveError={s.approveError}
            onApprove={(e) => onApprove(e, s.draft!.draft_id!)} onApproveAnalyze={(e) => onApproveAnalyze(e, s.draft!.draft_id!)} />
          </div>
        ) : null}
        {s.approved ? <p className="talk-approved">{APPROVED_LINE}</p> : null}
        {s.error ? <p className="talk-notice warn" role="alert">{s.error}</p> : null}
        {s.ceiling ? <p className="talk-notice warn" role="alert">{s.ceiling}</p> : null}
      </div>

      <div className="talk-compose">
        <textarea aria-label="Message to the PM" rows={3} value={s.text} maxLength={4000} placeholder="Write to the PM"
          disabled={s.phase !== "ready" || !!s.ceiling} onChange={(ev) => actions.setText(ev.target.value)} onKeyDown={onKey} />
        <div className="talk-acts">
          <button type="button" className="send" disabled={!canSend} onClick={send}>Send</button>
          <button type="button" className="make-plan" disabled={s.phase !== "ready" || s.running || !s.items.length} onClick={actions.makePlan}>
            Make a plan
          </button>
          <button type="button" className="new-chat" disabled={s.running} onClick={actions.newChat}>Start a new chat</button>
        </div>
      </div>
    </div>
  );
}

export default function TalkPanel({ pid, name }: { pid: string; name: string }) {
  const { state, actions } = useTalk(pid);
  const commands = usePortfolioCommandActions(pid, name);
  const approve = (e: EditablePlan, draftId: string) => actions.approve(planFromEditable(e), draftId);
  return (
    <ContextDrawer eyebrow="Before the next Analyze" title={`Talk first with ${name}'s PM`} backHref={to.desk(pid)} wide className="talk-drawer">
      <TalkPanelView
        name={name}
        state={state}
        actions={actions}
        analyzing={!!commands.analyzing}
        onApprove={(e, id) => {
          approve(e, id).catch((err: unknown) => console.warn("Talk First: the plan was not approved", err));
        }}
        onApproveAnalyze={(e, id) => {
          approveThenAnalyze(() => approve(e, id), () => commands.launchAnalysis("full"))
            .catch((err: unknown) => console.warn("Talk First: the plan was not approved, so Analyze did not start", err));
        }}
      />
    </ContextDrawer>
  );
}
