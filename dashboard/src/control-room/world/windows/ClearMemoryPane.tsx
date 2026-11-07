// Clear Memory inside Settings. Nothing changes until the name is typed and the button pressed. Same call as Classic.
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { crApi } from "../../lib/api";
import { ALWAYS_KEPT, OPTIONS, chosen, formatDay, optionCount, resultLines, type ClearMemoryChoice } from "../../settings/clearMemoryPlan";

const NOTHING: ClearMemoryChoice = { notes: false, lessons: false, history: false };

export default function ClearMemoryPane({ pid, name }: { pid: string; name: string }) {
  const qc = useQueryClient();
  const [step, setStep] = useState<"closed" | "choose" | "confirm" | "done">("closed");
  const [choice, setChoice] = useState<ClearMemoryChoice>(NOTHING);
  const [typed, setTyped] = useState("");
  const summary = useQuery({ queryKey: ["cr", "memory", pid], queryFn: () => crApi.memory(pid) });
  const clear = useMutation({
    mutationFn: () => crApi.clearMemory(pid, choice),
    onSuccess: async () => {
      setStep("done");
      await Promise.all([qc.invalidateQueries({ queryKey: ["cr", "memory", pid] }), qc.invalidateQueries({ queryKey: ["cr", "journal", pid] })]);
    },
  });
  const reset = () => {
    setStep("closed");
    setChoice(NOTHING);
    setTyped("");
    clear.reset();
  };
  const expected = name.trim();
  const picked = chosen(choice);
  const last = summary.data?.last_cleared_at;
  const hidden = summary.data?.history_hidden_before;

  if (step === "closed")
    return (
      <div className="lm-sub">
        <h3>Clear Memory</h3>
        <p className="lm-lead">Reset what the PM remembers. You choose what goes, and you confirm before anything changes.</p>
        {last || hidden ? (
          <p className="lm-lead">
            {last ? `Last cleared ${formatDay(last)}. ` : ""}
            {hidden ? `The PM doesn’t see anything from before ${formatDay(hidden)}.` : ""}
          </p>
        ) : null}
        <button type="button" className="lm-btn" onClick={() => setStep("choose")}>Clear Memory…</button>
      </div>
    );
  if (step === "choose")
    return (
      <div className="lm-sub">
        <h3>What Should The PM Forget?</h3>
        {OPTIONS.map((o) => (
          <label key={o.id} className="lm-check">
            <input type="checkbox" checked={choice[o.id]} onChange={(e) => setChoice((c) => ({ ...c, [o.id]: e.target.checked }))} />
            <span>
              <b>{o.label}</b> {o.detail}
              {optionCount(o.id, summary.data) ? <small>{optionCount(o.id, summary.data)}</small> : null}
            </span>
          </label>
        ))}
        <p className="lm-lead">{ALWAYS_KEPT}</p>
        <div className="lm-acts">
          <button type="button" className="lm-btn" onClick={reset}>Cancel</button>
          <button type="button" className="lm-btn pri" disabled={!picked.length} onClick={() => setStep("confirm")}>Continue</button>
        </div>
      </div>
    );
  if (step === "confirm")
    return (
      <div className="lm-sub">
        <h3>Clear Memory On {name}?</h3>
        <ul className="lm-ul">{picked.map((o) => <li key={o.id}>{o.consequence}</li>)}</ul>
        <p className="lm-lead">{ALWAYS_KEPT}</p>
        <p className="lm-lead">Nothing is deleted. Cleared files move to a dated folder inside the desk, and the clear is recorded, so it can be undone by hand on the server.</p>
        <label className="lm-fld">
          <span>Type {expected} To Confirm</span>
          <input className="lm-input" value={typed} onChange={(e) => setTyped(e.target.value)} autoComplete="off" spellCheck={false} />
        </label>
        {clear.isError ? <p className="lm-warn" role="alert"><b>Memory Was Not Cleared</b> {(clear.error as Error).message}</p> : null}
        <div className="lm-acts">
          <button
            type="button"
            className="lm-btn"
            onClick={() => {
              clear.reset();
              setStep("choose");
            }}
          >
            Back
          </button>
          <button type="button" className="lm-btn dan" disabled={typed.trim() !== expected || clear.isPending} onClick={() => clear.mutate()}>
            {clear.isPending ? "Clearing…" : "Clear Memory"}
          </button>
        </div>
      </div>
    );
  return (
    <div className="lm-sub" role="status">
      <h3>Memory Cleared</h3>
      <ul className="lm-ul">{clear.data ? resultLines(clear.data).map((l) => <li key={l}>{l}</li>) : null}</ul>
      {clear.data?.archive ? <p className="lm-lead">Cleared files are in {clear.data.archive} inside the desk.</p> : null}
      <div className="lm-acts">
        <button type="button" className="lm-btn" onClick={reset}>Done</button>
      </div>
    </div>
  );
}
