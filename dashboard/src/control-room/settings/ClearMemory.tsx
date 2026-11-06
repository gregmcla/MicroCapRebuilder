import { useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { crApi } from "../lib/api";
import {
  ALWAYS_KEPT,
  OPTIONS,
  chosen,
  formatDay,
  optionCount,
  resultLines,
  type ClearMemoryChoice,
} from "./clearMemoryPlan";

const NOTHING: ClearMemoryChoice = { notes: false, lessons: false, history: false };

/** Desk Settings, Memory section. Nothing changes until the operator confirms. */
export default function ClearMemory({ pid, portfolioName }: { pid: string; portfolioName: string }) {
  const queryClient = useQueryClient();
  const [step, setStep] = useState<"closed" | "choose" | "confirm" | "done">("closed");
  const [choice, setChoice] = useState<ClearMemoryChoice>(NOTHING);
  const [typedName, setTypedName] = useState("");
  const summary = useQuery({
    queryKey: ["cr", "memory", pid],
    queryFn: () => crApi.memory(pid),
  });
  const mutation = useMutation({
    mutationFn: () => crApi.clearMemory(pid, choice),
    onSuccess: async () => {
      setStep("done");
      await Promise.all([
        queryClient.invalidateQueries({ queryKey: ["cr", "memory", pid] }),
        queryClient.invalidateQueries({ queryKey: ["cr", "journal", pid] }),
      ]);
    },
  });

  const reset = () => {
    setStep("closed");
    setChoice(NOTHING);
    setTypedName("");
    mutation.reset();
  };
  const expectedName = portfolioName.trim();
  const picked = chosen(choice);
  const lastCleared = summary.data?.last_cleared_at;
  const hiddenBefore = summary.data?.history_hidden_before;

  if (step === "closed") {
    return (
      <div className="clear-memory">
        <span className="clear-memory-title">Clear Memory</span>
        <p>
          Reset what the PM remembers. You choose what goes, and you confirm before anything
          changes.
        </p>
        {lastCleared || hiddenBefore ? (
          <p>
            {lastCleared ? `Last cleared ${formatDay(lastCleared)}. ` : ""}
            {hiddenBefore ? `The PM doesn’t see anything from before ${formatDay(hiddenBefore)}.` : ""}
          </p>
        ) : null}
        <button type="button" onClick={() => setStep("choose")}>Clear Memory…</button>
      </div>
    );
  }

  if (step === "choose") {
    return (
      <div className="clear-memory">
        <span className="clear-memory-title">What Should The PM Forget?</span>
        <div className="clear-memory-options">
          {OPTIONS.map((option) => (
            <label key={option.id}>
              <input
                type="checkbox"
                checked={choice[option.id]}
                onChange={(event) =>
                  setChoice((current) => ({ ...current, [option.id]: event.target.checked }))
                }
              />
              <span>
                <b>{option.label}</b>
                <span>{option.detail}</span>
                {optionCount(option.id, summary.data) ? (
                  <em>{optionCount(option.id, summary.data)}</em>
                ) : null}
              </span>
            </label>
          ))}
        </div>
        <p>{ALWAYS_KEPT}</p>
        <div className="clear-memory-actions">
          <button type="button" onClick={reset}>Cancel</button>
          <button type="button" className="go" disabled={!picked.length} onClick={() => setStep("confirm")}>
            Continue
          </button>
        </div>
      </div>
    );
  }

  if (step === "confirm") {
    return (
      <div className="clear-memory">
        <span className="clear-memory-title">Clear Memory On {portfolioName}?</span>
        <ul>
          {picked.map((option) => <li key={option.id}>{option.consequence}</li>)}
        </ul>
        <p>{ALWAYS_KEPT}</p>
        <p>
          Nothing is deleted. Cleared files move to a dated folder inside the desk, and the clear
          is recorded, so it can be undone by hand on the server.
        </p>
        <label className="clear-memory-name">
          <span>Type <b>{expectedName}</b> To Confirm</span>
          <input
            value={typedName}
            onChange={(event) => setTypedName(event.target.value)}
            autoComplete="off"
            spellCheck={false}
          />
        </label>
        {mutation.isError ? (
          <div className="clear-memory-error" role="alert">
            <b>Memory Was Not Cleared</b>
            <p>{mutation.error instanceof Error ? mutation.error.message : String(mutation.error)}</p>
          </div>
        ) : null}
        <div className="clear-memory-actions">
          <button type="button" onClick={() => { mutation.reset(); setStep("choose"); }}>Back</button>
          <button
            type="button"
            className="danger"
            disabled={typedName.trim() !== expectedName || mutation.isPending}
            onClick={() => mutation.mutate()}
          >
            {mutation.isPending ? "Clearing…" : "Clear Memory"}
          </button>
        </div>
      </div>
    );
  }

  return (
    <div className="clear-memory" role="status">
      <span className="clear-memory-title">Memory Cleared</span>
      <ul>
        {mutation.data ? resultLines(mutation.data).map((line) => <li key={line}>{line}</li>) : null}
      </ul>
      {mutation.data?.archive ? (
        <p>Cleared files are in <code>{mutation.data.archive}</code> inside the desk.</p>
      ) : null}
      <div className="clear-memory-actions">
        <button type="button" onClick={reset}>Done</button>
      </div>
    </div>
  );
}
