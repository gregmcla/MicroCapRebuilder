import { useEffect, useRef, useState } from "react";
import { useMutation, useQueryClient } from "@tanstack/react-query";
import type { PortfolioMeta } from "../../../lib/types";
import { crApi } from "../../lib/api";
import { useAllPortfolios, useDeskState } from "../../lib/hooks";
import { usd } from "../../lib/format";
import { to } from "../../router";

type LifecycleVerb = "promote" | "pause" | "resume";
type PendingAction =
  | { type: "lifecycle"; verb: LifecycleVerb }
  | { type: "rename" }
  | { type: "capital"; direction: "deposit" | "withdraw" }
  | { type: "delete" }
  | null;

interface Receipt {
  title: string;
  detail: string;
  id: string;
}

const STATUS_COPY: Record<PortfolioMeta["status"], string> = {
  active: "In rotation · execution eligible through Trade Review",
  incubating: "In rotation · analyze and journal · execution locked",
  paused: "Out of rotation · execution locked · resumable",
  retired: "Persisted record · out of rotation · no supported restore",
};

async function refreshLifecycleQueries(
  queryClient: ReturnType<typeof useQueryClient>,
  pid: string,
) {
  await Promise.all([
    queryClient.invalidateQueries({ queryKey: ["cr", "portfolios"] }),
    queryClient.invalidateQueries({ queryKey: ["cr", "portfolios", "all"] }),
    queryClient.invalidateQueries({ queryKey: ["cr", "overview"] }),
    queryClient.invalidateQueries({ queryKey: ["cr", "status-vector"] }),
    queryClient.invalidateQueries({ queryKey: ["cr", "obligations"] }),
    queryClient.invalidateQueries({ queryKey: ["cr", "state", pid] }),
    queryClient.invalidateQueries({ queryKey: ["cr", "operations"] }),
    queryClient.invalidateQueries({ queryKey: ["cr", "journal", pid] }),
  ]);
}

export default function LifecycleRegistry({
  onFork,
}: {
  onFork: (parentId: string) => void;
}) {
  const queryClient = useQueryClient();
  const all = useAllPortfolios();
  const portfolios = all.data?.portfolios ?? [];
  const [selectedId, setSelectedId] = useState("");
  const effectiveId = selectedId || portfolios[0]?.id || "";
  const selected = portfolios.find((item) => item.id === effectiveId) ?? null;
  const state = useDeskState(effectiveId || null);
  const [pending, setPending] = useState<PendingAction>(null);
  const [renameValue, setRenameValue] = useState("");
  const [amountValue, setAmountValue] = useState("");
  const [capitalNote, setCapitalNote] = useState("");
  const [deleteConfirmation, setDeleteConfirmation] = useState("");
  const [receipt, setReceipt] = useState<Receipt | null>(null);
  const confirmationRef = useRef<HTMLElement>(null);

  useEffect(() => {
    if (!pending) return;
    const frame = requestAnimationFrame(() => {
      const reducedMotion = window.matchMedia("(prefers-reduced-motion: reduce)").matches;
      confirmationRef.current?.scrollIntoView({
        behavior: reducedMotion ? "auto" : "smooth",
        block: "nearest",
      });
    });
    return () => cancelAnimationFrame(frame);
  }, [pending]);

  const clearAction = () => {
    setPending(null);
    setRenameValue("");
    setAmountValue("");
    setCapitalNote("");
    setDeleteConfirmation("");
  };

  const lifecycleMutation = useMutation({
    mutationFn: ({ pid, verb }: { pid: string; verb: LifecycleVerb }) =>
      crApi.lifecycle(pid, verb),
    onSuccess: async (response) => {
      setReceipt({
        title: `${response.previous} → ${response.status}`,
        detail: "Canonical registry status and lifecycle journal were updated.",
        id: response.id,
      });
      clearAction();
      await refreshLifecycleQueries(queryClient, response.id);
    },
  });

  const renameMutation = useMutation({
    mutationFn: ({ pid, name }: { pid: string; name: string }) =>
      crApi.renamePortfolio(pid, name),
    onSuccess: async (response, variables) => {
      setReceipt({
        title: `Renamed to ${response.name}`,
        detail: "The stable portfolio ID and all persisted records are unchanged.",
        id: variables.pid,
      });
      clearAction();
      await refreshLifecycleQueries(queryClient, variables.pid);
    },
  });

  const capitalMutation = useMutation({
    mutationFn: ({
      pid,
      amount,
      note,
    }: {
      pid: string;
      amount: number;
      note: string;
    }) => crApi.recapitalize(pid, amount, note),
    onSuccess: async (response) => {
      setReceipt({
        title: `${response.action} ${usd(response.amount, { cents: true })}`,
        detail: `Cash after ledger event: ${usd(response.cash, { cents: true })}.`,
        id: response.id,
      });
      clearAction();
      await refreshLifecycleQueries(queryClient, response.id);
    },
  });

  const deleteMutation = useMutation({
    mutationFn: (pid: string) => crApi.deletePortfolio(pid),
    onSuccess: async (response) => {
      setReceipt({
        title: `Deleted ${response.name}`,
        detail: "Its registry entry and every file it owned are gone.",
        id: response.id,
      });
      clearAction();
      setSelectedId("");
      await refreshLifecycleQueries(queryClient, response.id);
    },
  });

  const mutationError =
    pending?.type === "lifecycle"
      ? lifecycleMutation.error
      : pending?.type === "delete"
        ? deleteMutation.error
      : pending?.type === "rename"
        ? renameMutation.error
        : pending?.type === "capital"
          ? capitalMutation.error
          : null;
  const busy =
    lifecycleMutation.isPending ||
    renameMutation.isPending ||
    capitalMutation.isPending ||
    deleteMutation.isPending;
  const amount = Number(amountValue.replace(/[^0-9.]/g, "")) || 0;
  const signedAmount =
    pending?.type === "capital" && pending.direction === "withdraw" ? -amount : amount;
  const capitalInvalid =
    amount <= 0 ||
    (signedAmount < 0 && state.data != null && amount > state.data.cash);
  const lifecycleLabel =
    pending?.type === "lifecycle"
      ? pending.verb === "promote"
        ? "Promote to active"
        : pending.verb === "pause"
          ? "Pause portfolio"
          : "Resume portfolio"
      : "";

  const selectPortfolio = (id: string) => {
    setSelectedId(id);
    setReceipt(null);
    clearAction();
  };

  return (
    <section className="registry-management">
      <header className="registry-head">
        <div>
          <span className="microlabel">Canonical portfolio registry</span>
          <h3>{portfolios.length} persisted portfolios</h3>
        </div>
        <p>Paused and retired records remain visible here so lifecycle state can never strand a portfolio.</p>
      </header>

      {all.isLoading ? (
        <div className="registry-loading"><span className="led warn" /> Reading the full registry…</div>
      ) : all.isError ? (
        <div className="registry-error" role="alert">
          <b>Registry unavailable</b>
          <p>{all.error instanceof Error ? all.error.message : String(all.error)}</p>
          <button type="button" onClick={() => all.refetch()}>Retry</button>
        </div>
      ) : (
        <div className="registry-layout">
          <div className="registry-list" role="listbox" aria-label="Portfolio registry">
            {portfolios.map((portfolio) => (
              <button
                key={portfolio.id}
                type="button"
                role="option"
                aria-selected={portfolio.id === effectiveId}
                className={`${portfolio.status}${portfolio.id === effectiveId ? " on" : ""}`}
                onClick={() => selectPortfolio(portfolio.id)}
              >
                <span className={`led ${portfolio.status === "active" ? "ok" : portfolio.status === "incubating" ? "info" : portfolio.status === "paused" ? "warn" : "off"}`} />
                <span>
                  <b>{portfolio.name}</b>
                  <small>{portfolio.id} · {portfolio.universe}</small>
                </span>
                <em>{portfolio.status}</em>
              </button>
            ))}
          </div>

          <div className="registry-detail">
            {selected ? (
              <>
                <header>
                  <div>
                    <span className="microlabel">Selected portfolio</span>
                    <h4>{selected.name}</h4>
                    <code>{selected.id}</code>
                  </div>
                  <span className={`registry-status ${selected.status}`}>{selected.status}</span>
                </header>
                <p className="registry-status-copy">{STATUS_COPY[selected.status]}</p>
                <dl className="registry-facts">
                  <div><dt>Starting capital</dt><dd>{usd(selected.starting_capital, { cents: true })}</dd></div>
                  <div><dt>Current cash</dt><dd>{state.isLoading ? "Loading…" : state.data ? usd(state.data.cash, { cents: true }) : "Unavailable"}</dd></div>
                  <div><dt>Rotation</dt><dd>{selected.in_rotation ? "included" : "excluded"}</dd></div>
                  <div><dt>Execution</dt><dd>{selected.can_execute ? "eligible" : "locked"}</dd></div>
                  <div><dt>Aggregates</dt><dd>{selected.counts_toward_aggregates ? "included" : "excluded"}</dd></div>
                  <div><dt>Created</dt><dd>{selected.created ? new Date(selected.created).toLocaleDateString() : "Unavailable"}</dd></div>
                </dl>

                <div className="registry-actions">
                  {selected.status === "incubating" ? (
                    <button type="button" onClick={() => setPending({ type: "lifecycle", verb: "promote" })}>Promote</button>
                  ) : null}
                  {selected.status === "active" ? (
                    <button type="button" onClick={() => setPending({ type: "lifecycle", verb: "pause" })}>Pause</button>
                  ) : null}
                  {selected.status === "paused" ? (
                    <button type="button" onClick={() => setPending({ type: "lifecycle", verb: "resume" })}>Resume</button>
                  ) : null}
                  {selected.status !== "retired" ? (
                    <>
                      <button type="button" onClick={() => onFork(selected.id)}>Fork</button>
                      <button type="button" onClick={() => {
                        setRenameValue(selected.name);
                        setPending({ type: "rename" });
                      }}>Rename</button>
                    </>
                  ) : null}
                  {selected.in_rotation ? (
                    <>
                      <button type="button" onClick={() => setPending({ type: "capital", direction: "deposit" })}>Deposit</button>
                      <button type="button" onClick={() => setPending({ type: "capital", direction: "withdraw" })}>Withdraw</button>
                    </>
                  ) : null}
                  {selected.status === "paused" || selected.status === "retired" ? (
                    <button type="button" className="delete" onClick={() => setPending({ type: "delete" })}>Delete…</button>
                  ) : null}
                  <a href={to.desk(selected.id)}>Open Portfolio →</a>
                </div>

                {receipt ? (
                  <div className="registry-receipt" role="status">
                    <span className="led ok" />
                    <div><b>{receipt.title}</b><p>{receipt.detail}</p><code>{receipt.id}</code></div>
                    <button type="button" onClick={() => setReceipt(null)}>Dismiss</button>
                  </div>
                ) : null}

                {pending?.type === "lifecycle" ? (
                  <section ref={confirmationRef} className="registry-confirm">
                    <span className="microlabel">Review lifecycle transition</span>
                    <h5>{lifecycleLabel}</h5>
                    <p>
                      {pending.verb === "promote"
                        ? "Promotion makes this portfolio execution-eligible. Proposals still require Trade Review and explicit Commit Execution."
                        : pending.verb === "pause"
                          ? "Pausing removes this portfolio from scan/analyze rotation and canonically locks execution. Its books and history remain."
                          : "Resuming returns this portfolio to active rotation and execution eligibility under normal guardrails."}
                    </p>
                    <dl>
                      <div><dt>Before</dt><dd>{selected.status}</dd></div>
                      <div><dt>After</dt><dd>{pending.verb === "pause" ? "paused" : "active"}</dd></div>
                    </dl>
                    <div>
                      <button type="button" onClick={clearAction}>Cancel</button>
                      <button
                        type="button"
                        className="confirm"
                        disabled={busy}
                        onClick={() => lifecycleMutation.mutate({ pid: selected.id, verb: pending.verb })}
                      >
                        Confirm {lifecycleLabel}
                      </button>
                    </div>
                  </section>
                ) : null}

                {pending?.type === "rename" ? (
                  <section ref={confirmationRef} className="registry-confirm">
                    <span className="microlabel">Review display-name change</span>
                    <h5>Rename portfolio</h5>
                    <label>
                      <span>New display name</span>
                      <input value={renameValue} onChange={(event) => setRenameValue(event.target.value)} />
                    </label>
                    <dl>
                      <div><dt>Before</dt><dd>{selected.name}</dd></div>
                      <div><dt>After</dt><dd>{renameValue.trim() || "—"}</dd></div>
                    </dl>
                    <p>The stable ID remains <code>{selected.id}</code>; routes and historical records do not move.</p>
                    <div>
                      <button type="button" onClick={clearAction}>Cancel</button>
                      <button
                        type="button"
                        className="confirm"
                        disabled={busy || !renameValue.trim() || renameValue.trim() === selected.name}
                        onClick={() => renameMutation.mutate({ pid: selected.id, name: renameValue.trim() })}
                      >
                        Confirm Rename
                      </button>
                    </div>
                  </section>
                ) : null}

                {pending?.type === "capital" ? (
                  <section ref={confirmationRef} className="registry-confirm">
                    <span className="microlabel">Review capital ledger event</span>
                    <h5>{pending.direction === "deposit" ? "Deposit capital" : "Withdraw cash"}</h5>
                    <div className="registry-capital-fields">
                      <label>
                        <span>Amount ($)</span>
                        <input value={amountValue} inputMode="decimal" onChange={(event) => setAmountValue(event.target.value)} />
                      </label>
                      <label>
                        <span>Ledger note (optional)</span>
                        <input value={capitalNote} onChange={(event) => setCapitalNote(event.target.value)} />
                      </label>
                    </div>
                    <dl>
                      <div><dt>Cash now</dt><dd>{state.data ? usd(state.data.cash, { cents: true }) : "Unavailable"}</dd></div>
                      <div><dt>Ledger event</dt><dd>{signedAmount < 0 ? "−" : "+"}{usd(amount, { cents: true })}</dd></div>
                      <div><dt>Estimated cash after</dt><dd>{state.data ? usd(state.data.cash + signedAmount, { cents: true }) : "Unavailable"}</dd></div>
                    </dl>
                    {capitalInvalid && amount > 0 ? (
                      <p className="registry-field-error">
                        {signedAmount < 0 && state.data && amount > state.data.cash
                          ? `Withdrawal exceeds available cash by ${usd(amount - state.data.cash, { cents: true })}.`
                          : "Enter a positive amount."}
                      </p>
                    ) : null}
                    <p>Capital events append DEPOSIT/WITHDRAW transactions so cash and return denominators remain auditable.</p>
                    <div>
                      <button type="button" onClick={clearAction}>Cancel</button>
                      <button
                        type="button"
                        className="confirm"
                        disabled={busy || capitalInvalid}
                        onClick={() => capitalMutation.mutate({ pid: selected.id, amount: signedAmount, note: capitalNote })}
                      >
                        Confirm {pending.direction}
                      </button>
                    </div>
                  </section>
                ) : null}

                {pending?.type === "delete" ? (
                  <section ref={confirmationRef} className="registry-confirm delete">
                    <span className="microlabel">Permanent</span>
                    <h5>Delete {selected.name}</h5>
                    <p>
                      This removes the desk from the registry and deletes its folder: transactions,
                      positions, journal, decisions and learning history. There is no undo.
                    </p>
                    <label>
                      <span>Type <b>{selected.name}</b> exactly</span>
                      <input value={deleteConfirmation} onChange={(event) => setDeleteConfirmation(event.target.value)} />
                    </label>
                    <div>
                      <button type="button" onClick={clearAction}>Cancel</button>
                      <button
                        type="button"
                        className="danger"
                        disabled={busy || deleteConfirmation !== selected.name}
                        onClick={() => deleteMutation.mutate(selected.id)}
                      >
                        Delete permanently
                      </button>
                    </div>
                  </section>
                ) : null}

                {mutationError ? (
                  <div className="registry-mutation-error" role="alert">
                    <b>Lifecycle action failed — no success is being inferred.</b>
                    <p>{mutationError instanceof Error ? mutationError.message : String(mutationError)}</p>
                  </div>
                ) : null}
              </>
            ) : (
              <p className="registry-empty">Select a portfolio from the registry.</p>
            )}
          </div>
        </div>
      )}
    </section>
  );
}
