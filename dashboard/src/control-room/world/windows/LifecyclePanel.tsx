// One desk's lifecycle, shown under the Fleet table: promote, pause, resume, fork, rename, deposit, withdraw, delete.
// Each action asks first and makes the same call as Classic's registry.
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import type { PortfolioMeta } from "../../../lib/types";
import { crApi } from "../../lib/api";
import { usd } from "../../lib/format";
import { useDeskState } from "../../lib/hooks";
import { to } from "../../router";
import { Stat } from "../sections/common";
import { shortDate, titleWords } from "../sections/text";

type Verb = "promote" | "pause" | "resume";
type Pending = { type: "lifecycle"; verb: Verb } | { type: "rename" } | { type: "capital"; direction: "deposit" | "withdraw" } | { type: "delete" } | null;

const STATUS_COPY: Record<PortfolioMeta["status"], string> = {
  active: "In rotation. Can execute through Trade Review.",
  incubating: "In rotation. Analyzes and journals, but can’t execute.",
  paused: "Out of rotation. Can’t execute. You can resume it.",
  retired: "Kept on record, out of rotation.",
};
const VERB_COPY: Record<Verb, [string, string]> = {
  promote: ["Promote To Active", "This desk becomes able to execute. Proposals still need Trade Review and your commit."],
  pause: ["Pause Desk", "This removes the desk from scan and analyze rotation and locks execution. Its books and history stay."],
  resume: ["Resume Desk", "This returns the desk to active rotation and execution under the normal guardrails."],
};

export default function LifecyclePanel({ meta, onFork, onDeleted }: { meta: PortfolioMeta; onFork(id: string): void; onDeleted(): void }) {
  const qc = useQueryClient();
  const pid = meta.id;
  const state = useDeskState(pid);
  const [pending, setPending] = useState<Pending>(null);
  const [nameValue, setNameValue] = useState("");
  const [amountValue, setAmountValue] = useState("");
  const [note, setNote] = useState("");
  const [typed, setTyped] = useState("");
  const [receipt, setReceipt] = useState<string | null>(null);
  const clear = () => {
    setPending(null);
    setNameValue("");
    setAmountValue("");
    setNote("");
    setTyped("");
  };
  const refresh = () =>
    Promise.all([["portfolios"], ["portfolios", "all"], ["overview"], ["status-vector"], ["obligations"], ["state", pid], ["operations"], ["journal", pid]].map((k) => qc.invalidateQueries({ queryKey: ["cr", ...k] })));
  const lifecycle = useMutation({
    mutationFn: (verb: Verb) => crApi.lifecycle(pid, verb),
    onSuccess: async (r) => {
      setReceipt(`${titleWords(r.previous)} To ${titleWords(r.status)}.`);
      clear();
      await refresh();
    },
  });
  const rename = useMutation({
    mutationFn: (name: string) => crApi.renamePortfolio(pid, name),
    onSuccess: async (r) => {
      setReceipt(`Renamed To ${r.name}.`);
      clear();
      await refresh();
    },
  });
  const capital = useMutation({
    mutationFn: ({ amount, note: n }: { amount: number; note: string }) => crApi.recapitalize(pid, amount, n),
    onSuccess: async (r) => {
      setReceipt(`${titleWords(r.action)} ${usd(r.amount, { cents: true })}. Cash is now ${usd(r.cash, { cents: true })}.`);
      clear();
      await refresh();
    },
  });
  const remove = useMutation({
    mutationFn: () => crApi.deletePortfolio(pid),
    onSuccess: async () => {
      clear();
      onDeleted();
      await refresh();
    },
  });
  const error = pending?.type === "lifecycle" ? lifecycle.error : pending?.type === "delete" ? remove.error : pending?.type === "rename" ? rename.error : pending?.type === "capital" ? capital.error : null;
  const busy = lifecycle.isPending || rename.isPending || capital.isPending || remove.isPending;
  const amount = Number(amountValue.replace(/[^0-9.]/g, "")) || 0;
  const signed = pending?.type === "capital" && pending.direction === "withdraw" ? -amount : amount;
  const cash = state.data?.cash;
  const capitalBad = amount <= 0 || (signed < 0 && cash != null && amount > cash);
  const on = (p: Pending) => JSON.stringify(pending) === JSON.stringify(p);
  const pick = (p: NonNullable<Pending>) => {
    if (on(p)) clear();
    else {
      clear();
      setPending(p);
    }
    setReceipt(null);
  };
  return (
    <div className="lm-life">
      <h3>{meta.name}</h3>
      <div className="lm-stats">
        <Stat value={usd(meta.starting_capital)} label="Starting Capital" />
        <Stat value={cash != null ? usd(cash) : state.isLoading ? "…" : "Unavailable"} label="Current Cash" />
        <Stat value={meta.in_rotation ? "In Rotation" : "Out Of Rotation"} label="Rotation" />
        <Stat value={meta.can_execute ? "Enabled" : "Locked"} label="Execution" />
      </div>
      <p className="lm-lead">{STATUS_COPY[meta.status]}{meta.created ? ` Created ${shortDate(meta.created)}.` : ""}</p>
      <div className="lm-acts">
        {meta.status === "incubating" ? <button type="button" className="lm-btn" aria-pressed={on({ type: "lifecycle", verb: "promote" })} onClick={() => pick({ type: "lifecycle", verb: "promote" })}>Promote</button> : null}
        {meta.status === "active" ? <button type="button" className="lm-btn" aria-pressed={on({ type: "lifecycle", verb: "pause" })} onClick={() => pick({ type: "lifecycle", verb: "pause" })}>Pause</button> : null}
        {meta.status === "paused" ? <button type="button" className="lm-btn" aria-pressed={on({ type: "lifecycle", verb: "resume" })} onClick={() => pick({ type: "lifecycle", verb: "resume" })}>Resume</button> : null}
        {meta.status !== "retired" ? (
          <>
            <button type="button" className="lm-btn" onClick={() => onFork(pid)}>Fork</button>
            <button
              type="button"
              className="lm-btn"
              aria-pressed={on({ type: "rename" })}
              onClick={() => {
                pick({ type: "rename" });
                setNameValue(meta.name);
              }}
            >
              Rename
            </button>
          </>
        ) : null}
        {meta.in_rotation ? (
          <>
            <button type="button" className="lm-btn" aria-pressed={on({ type: "capital", direction: "deposit" })} onClick={() => pick({ type: "capital", direction: "deposit" })}>Deposit</button>
            <button type="button" className="lm-btn" aria-pressed={on({ type: "capital", direction: "withdraw" })} onClick={() => pick({ type: "capital", direction: "withdraw" })}>Withdraw</button>
          </>
        ) : null}
        {meta.status === "paused" || meta.status === "retired" ? <button type="button" className="lm-btn dq" aria-pressed={on({ type: "delete" })} onClick={() => pick({ type: "delete" })}>Delete…</button> : null}
        {meta.in_rotation || meta.status === "paused" ? <a className="lm-btn" href={to.desk(pid)} style={{ textDecoration: "none" }}>Open Desk</a> : null}
      </div>
      {receipt ? <p className="lm-saved" style={{ marginTop: 12 }} role="status"><b>Done</b> {receipt}</p> : null}
      {pending?.type === "lifecycle" ? (
        <div className="lm-rev">
          <h3>{VERB_COPY[pending.verb][0]}</h3>
          <p className="lm-lead">{VERB_COPY[pending.verb][1]}</p>
          <div className="lm-diff">
            <b>Status</b>
            <div><span>Before</span>{titleWords(meta.status)}</div>
            <div><span>After</span>{pending.verb === "pause" ? "Paused" : "Active"}</div>
          </div>
          <div className="lm-acts">
            <button type="button" className="lm-btn" onClick={clear}>Cancel</button>
            <button type="button" className="lm-btn pri" disabled={busy} onClick={() => lifecycle.mutate(pending.verb)}>Confirm</button>
          </div>
        </div>
      ) : null}
      {pending?.type === "rename" ? (
        <div className="lm-rev">
          <label className="lm-fld">
            <span>New Display Name</span>
            <input className="lm-input" value={nameValue} onChange={(e) => setNameValue(e.target.value)} />
            <small>The stable ID stays {pid}, so links and records don’t move.</small>
          </label>
          <div className="lm-acts">
            <button type="button" className="lm-btn" onClick={clear}>Cancel</button>
            <button type="button" className="lm-btn pri" disabled={busy || !nameValue.trim() || nameValue.trim() === meta.name} onClick={() => rename.mutate(nameValue.trim())}>Confirm Rename</button>
          </div>
        </div>
      ) : null}
      {pending?.type === "capital" ? (
        <div className="lm-rev">
          <h3>{pending.direction === "deposit" ? "Deposit Capital" : "Withdraw Cash"}</h3>
          <div className="lm-two">
            <label className="lm-fld">
              <span>Amount ($)</span>
              <input className="lm-input" value={amountValue} inputMode="decimal" onChange={(e) => setAmountValue(e.target.value)} />
            </label>
            <label className="lm-fld">
              <span>Ledger Note (Optional)</span>
              <input className="lm-input" value={note} onChange={(e) => setNote(e.target.value)} />
            </label>
          </div>
          <div className="lm-ro"><span>Cash Now</span><b>{cash != null ? usd(cash, { cents: true }) : "Unavailable"}</b></div>
          <div className="lm-ro"><span>Ledger Event</span><b>{signed < 0 ? "−" : "+"}{usd(amount, { cents: true })}</b></div>
          <div className="lm-ro"><span>Estimated Cash After</span><b>{cash != null ? usd(cash + signed, { cents: true }) : "Unavailable"}</b></div>
          {capitalBad && amount > 0 && cash != null ? <p className="lm-warn">This is {usd(amount - cash, { cents: true })} more than the desk’s cash.</p> : null}
          <p className="lm-lead">Deposits and withdrawals go on the ledger so cash and returns stay auditable.</p>
          <div className="lm-acts">
            <button type="button" className="lm-btn" onClick={clear}>Cancel</button>
            <button type="button" className="lm-btn pri" disabled={busy || capitalBad} onClick={() => capital.mutate({ amount: signed, note })}>Record {pending.direction === "deposit" ? "Deposit" : "Withdrawal"}</button>
          </div>
        </div>
      ) : null}
      {pending?.type === "delete" ? (
        <div className="lm-rev">
          <h3>Delete {meta.name}</h3>
          <p className="lm-lead">This removes the desk from the registry and deletes its folder: transactions, positions, journal, decisions and learning history. There is no undo.</p>
          <label className="lm-fld">
            <span>Type {meta.name} To Delete</span>
            <input className="lm-input" value={typed} onChange={(e) => setTyped(e.target.value)} autoComplete="off" spellCheck={false} />
          </label>
          <div className="lm-acts">
            <button type="button" className="lm-btn" onClick={clear}>Cancel</button>
            <button type="button" className="lm-btn dan" disabled={busy || typed !== meta.name} onClick={() => remove.mutate()}>Delete Permanently</button>
          </div>
        </div>
      ) : null}
      {error ? <p className="lm-warn" role="alert" style={{ marginTop: 12 }}><b>That Failed, Nothing Is Assumed To Have Changed</b> {error instanceof Error ? error.message : String(error)}</p> : null}
    </div>
  );
}
