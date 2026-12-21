// Trade Review in the world. Every rule (autosave, feasibility, two-phase arm and commit) comes from
// useTradeReview, the same hook Classic uses. This file only decides how it looks.
import { useEffect, useMemo, useRef, useState, type MutableRefObject, type RefObject } from "react";
import { play } from "../../lib/sounds";
import { useDecisionTrace, useLatestCall, usePortfolioConfig, useWatchlist } from "../lib/hooks";
import { num, usd } from "../lib/format";
import { exitReasonLabel } from "../review/exitReasons";
import { closeoutLine, deskJournalOn, executionDisposition, isWarned, quoteProvenanceLabel, REASONS, reasonLabel } from "../review/state";
import { useTradeReview } from "../review/useTradeReview";
import type { ExecuteResult, ReviewedAction } from "../lib/types";
import { string, traceStep } from "../observatory/fieldModel";
import { to, type AnalysisMode } from "../router";
import type { ScenePick, WorldScene } from "./engine/scene";
import { titleWords } from "./sections/text";
import PlanResponseWorld from "./PlanResponseWorld";
import { flagsByProposal } from "../review/planReview";

const LIMIT_LABELS: Record<string, string> = {
  MAX_INVESTED_PCT: "maximum invested",
  MIN_CASH_PCT: "minimum cash",
  INSUFFICIENT_CASH: "not enough cash",
  MAX_POSITION_PCT: "maximum position size",
  MAX_LOSS_AT_STOP_PCT: "maximum loss at stop",
  MAX_POSITIONS: "maximum positions",
};
const REASON_TITLE = (r: (typeof REASONS)[number]) => titleWords(reasonLabel(r));
const money = (n: number) => usd(n, { cents: true });

export interface ReviewCallbacks {
  onPick(ticker: string): void;
  onHover(ticker: string | null): void;
}

function firstSentence(text: string): [string, string] {
  const m = text.match(/^[\s\S]+?[.!?](?=\s+[A-Z(“"]|\s*$)/);
  if (!m) return [text, ""];
  return [m[0], text.slice(m[0].length).trim()];
}

function rowFacts(r: ReviewedAction) {
  const o = r.original;
  const shares = r.modified_shares ?? o.shares;
  const value = shares * o.price;
  return { o, id: o.proposal_id, sell: o.action_type === "SELL", shares, value, stop: r.modified_stop ?? o.stop_loss, target: r.modified_target ?? o.take_profit };
}

export default function ReviewWorld({
  pid,
  name,
  mode,
  urlState,
  equity,
  sceneRef,
  callbacksRef,
  onClose,
}: {
  pid: string;
  name: string;
  mode: AnalysisMode;
  urlState: string | null;
  equity: number;
  sceneRef: RefObject<WorldScene | null>;
  callbacksRef: MutableRefObject<ReviewCallbacks | null>;
  onClose(): void;
}) {
  const rv = useTradeReview(pid, urlState, mode);
  const { rows, sells, buys, vetoed, model, dispatch, d, slot, locked } = rv;
  const { data: latestCall } = useLatestCall(pid);
  const { data: watch } = useWatchlist(pid);
  const fallbackTrace = useDecisionTrace(pid, rv.isFallbackBatch ? slot?.trace_id ?? null : null);
  const fallbackReason = rv.fallbackReason || string(traceStep(fallbackTrace.data, "ai_allocator_fallback")?.reason);
  const [open, setOpen] = useState<string | null>(null);
  const [confirmDiscard, setConfirmDiscard] = useState(false);
  const [card, setCard] = useState<{ ticker: string; x: number; y: number; r: number } | null>(null);
  const cardHover = useRef(false);
  const closeTimer = useRef<number | null>(null);
  const panelRef = useRef<HTMLDivElement>(null);

  const sectors = useMemo(() => {
    const m = new Map<string, string>();
    (watch?.candidates ?? []).forEach((c) => m.set(c.ticker, c.sector ?? ""));
    return m;
  }, [watch?.candidates]);

  // The orbs follow the decisions.
  const picks = useMemo<ScenePick[]>(() => {
    const out: ScenePick[] = [...sells, ...buys].map((r) => {
      const f = rowFacts(r);
      const dec = model.rows[f.id];
      return {
        ticker: f.o.ticker,
        sector: sectors.get(f.o.ticker) ?? "",
        side: f.sell ? "sell" : "buy",
        value: f.value,
        state: dec?.decision === "accept" ? "accept" : dec?.decision === "pass" ? "pass" : dec?.decision === "reject" ? (dec.reason_code ? "reject" : "need") : "none",
      };
    });
    vetoed.forEach((v) => out.push({ ticker: v.original.ticker, sector: sectors.get(v.original.ticker) ?? "", side: "stopped", value: v.original.shares * v.original.price, state: "none" }));
    return out;
  }, [sells, buys, vetoed, model.rows, sectors]);
  useEffect(() => {
    sceneRef.current?.setPicks(rv.committed || rv.isConflict ? [] : picks);
  }, [picks, sceneRef, rv.committed, rv.isConflict]);
  useEffect(() => {
    const scene = sceneRef;
    return () => scene.current?.setPicks(null);
  }, [sceneRef]);

  useEffect(() => {
    callbacksRef.current = {
      onPick: (t) => {
        setOpen(t);
        setCard(null);
        requestAnimationFrame(() => panelRef.current?.querySelector<HTMLElement>(`[data-row="${t}"]`)?.scrollIntoView({ block: "nearest", behavior: "smooth" }));
      },
      onHover: (t) => {
        if (closeTimer.current) window.clearTimeout(closeTimer.current);
        closeTimer.current = null;
        if (t) {
          const p = sceneRef.current?.pickScreen(t);
          const row = rows.find((r) => r.original.ticker === t);
          if (p && row && !locked) setCard({ ticker: t, ...p });
          else setCard(null);
        } else {
          closeTimer.current = window.setTimeout(() => {
            if (!cardHover.current) setCard(null);
          }, 240);
        }
      },
    };
  });

  const decide = (id: string, decision: "accept" | "reject" | "pass") => {
    const cur = model.rows[id]?.decision ?? null;
    const next = cur === decision ? null : decision;
    play(next === "accept" ? "approve" : next === "reject" ? "reject" : "controlClick");
    dispatch({ type: "decide", id, decision: next });
  };
  const decisionButtons = (r: ReviewedAction, withDetails: boolean) => {
    const f = rowFacts(r);
    const dec = model.rows[f.id];
    return (
      <>
        <div className="lm-dec">
          <button type="button" className={`lm-btn ${dec?.decision === "accept" ? "onA" : ""}`} disabled={locked} aria-pressed={dec?.decision === "accept"} onClick={() => decide(f.id, "accept")}>
            {dec?.decision === "accept" ? "Approved" : "Approve"}
          </button>
          <button type="button" className={`lm-btn ${dec?.decision === "pass" ? "onP" : ""}`} disabled={locked} aria-pressed={dec?.decision === "pass"} title="Not executed, and the PM is not told" onClick={() => decide(f.id, "pass")}>
            {dec?.decision === "pass" ? "Passed" : "Pass"}
          </button>
          <button type="button" className={`lm-btn ${dec?.decision === "reject" ? "onR" : ""}`} disabled={locked} aria-pressed={dec?.decision === "reject"} onClick={() => decide(f.id, "reject")}>
            {dec?.decision === "reject" ? "Rejected" : "Reject"}
          </button>
          {withDetails ? (
            <button
              type="button"
              className="lm-btn"
              onClick={() => {
                setOpen(f.o.ticker);
                setCard(null);
                requestAnimationFrame(() => panelRef.current?.querySelector<HTMLElement>(`[data-row="${f.o.ticker}"]`)?.scrollIntoView({ block: "nearest", behavior: "smooth" }));
              }}
            >
              Details
            </button>
          ) : (
            <a className="lm-btn" href={to.position(pid, f.o.ticker, "watchlist")} style={{ textDecoration: "none" }}>Chart</a>
          )}
        </div>
        {dec?.decision === "reject" ? (
          <div className="lm-chips" role="group" aria-label={`Reason for rejecting ${f.o.ticker}`}>
            {REASONS.map((reason) => (
              <button key={reason} type="button" className={`lm-chip ${dec.reason_code === reason ? "on" : ""}`} disabled={locked} aria-pressed={dec.reason_code === reason} onClick={() => dispatch({ type: "reason", id: f.id, reason })}>
                {REASON_TITLE(reason)}
              </button>
            ))}
          </div>
        ) : null}
      </>
    );
  };

  const cardRow = card ? rows.find((r) => r.original.ticker === card.ticker) : null;
  // Warned trades are left out of Approve All: each needs its own decision.
  const bulkRows = rows.filter((r) => !isWarned(r));
  const allAccepted = bulkRows.every((r) => model.rows[r.original.proposal_id]?.decision === "accept");
  const totals = useMemo(() => {
    let sellV = 0;
    let buyV = 0;
    let risk = 0;
    rows.forEach((r) => {
      const f = rowFacts(r);
      if (f.sell) sellV += f.value;
      else {
        buyV += f.value;
        if (f.stop != null) risk += Math.max(0, (f.o.price - f.stop) * f.shares);
      }
    });
    return { sellV, buyV, risk };
  }, [rows]);
  const share = (v: number) => (equity ? `${((v / equity) * 100).toFixed(1)}%` : "");
  const thesisText = slot?.trace_id && latestCall?.trace_id === slot.trace_id && !rv.isFallbackBatch ? (latestCall.thesis ?? "").trim() : "";
  const [thesisHead, thesisRest] = firstSentence(thesisText);
  const planReview = slot?.operator_plan ?? null;
  const planFlags = flagsByProposal(planReview);
  const noBatch = slot !== undefined && rows.length === 0;
  const session = rv.executionSessionLabel === "market closed" ? "Market Closed" : titleWords(rv.executionSessionLabel);
  const title = rows.length === 1 ? "One Trade To Review" : `${rows.length} Trades To Review`;

  const row = (r: ReviewedAction) => {
    const f = rowFacts(r);
    const isOpen = open === f.o.ticker;
    const dec = model.rows[f.id];
    const dependent = !rv.feasible && dec?.decision === "accept" && rv.dependents.includes(f.o.ticker);
    const fundCut = !rv.feasible && dec?.decision === "reject";
    return (
      <div key={f.id} className="lm-rw" data-row={f.o.ticker}>
        <button type="button" className="hd" aria-expanded={isOpen} onClick={() => setOpen(isOpen ? null : f.o.ticker)} onMouseEnter={() => sceneRef.current?.hoverPick(f.o.ticker)} onMouseLeave={() => sceneRef.current?.hoverPick(null)}>
          <b>{f.o.ticker}</b>
          <span className="m">{f.sell ? "Sell " : ""}{usd(f.value)}{share(f.value) ? `, ${share(f.value)}` : ""}</span>
          {dec?.decision === "accept" ? <em className="pos">Approved</em> : dec?.decision === "pass" ? <em>Passed</em> : dec?.decision === "reject" ? (dec.reason_code ? <em className="neg">Rejected</em> : <em className="amb">Needs Reason</em>) : <em>Undecided</em>}
        </button>
        {dependent ? <p className="lm-warn" style={{ margin: "0 0 6px" }}>A size or cash limit stops this as approved.</p> : null}
        {fundCut ? <p className="lm-warn" style={{ margin: "0 0 6px" }}>Rejecting this removed funding the buys need.</p> : null}
        {f.sell ? <p className="planflag">{exitReasonLabel(r.exit_reason)}</p> : null}
        {[...(r.warnings ?? []), ...(planFlags.get(f.id) ?? [])].map((t) => <p key={t} className="planflag">{t}</p>)}
        {isOpen ? (
          <div className="bd">
            <div className="lm-lv">
              {f.sell ? (
                <>
                  <span><i>Shares</i> {num(f.shares)}</span>
                  <span><i>Price</i> {money(f.o.price)}</span>
                </>
              ) : (
                <>
                  <span><i>Shares</i> {num(f.shares)}</span>
                  <span><i>Entry</i> {money(f.o.price)}</span>
                  {f.stop != null ? <span><i>Stop</i> {money(f.stop)}</span> : null}
                  {f.target != null ? <span><i>Target</i> {money(f.target)}</span> : null}
                </>
              )}
            </div>
            <p>{r.ai_reasoning || "No reasoning was stored for this trade."}</p>
            {decisionButtons(r, false)}
            {dec?.decision === "pass" ? null : (
              <label className="lm-fld">
                <span>Note To The PM (Optional)</span>
                <input className="lm-input" style={{ maxWidth: "none" }} defaultValue={dec?.note ?? ""} disabled={locked} autoComplete="off" onChange={(e) => dispatch({ type: "note", id: f.id, note: e.target.value })} />
              </label>
            )}
          </div>
        ) : null}
      </div>
    );
  };

  return (
    <>
      <aside ref={panelRef} className="lm-rpanel" aria-label="Trade Review">
        {rv.isConflict ? (
          <ConflictResult pid={pid} name={name} detail={rv.result?.body?.detail} />
        ) : rv.committed && rv.result ? (
          <ExecResult pid={pid} name={name} mode={mode} result={rv.result} rejectedN={d.rejectedCount} passedN={d.passedIds.length} approvedN={d.approvedIds.length} onBack={onClose} />
        ) : rv.committed ? (
          <div className="pscroll"><h2>Preview Of A Result</h2><p className="lm-lead">This is a display state from the old page’s gallery. Nothing was sent.</p></div>
        ) : noBatch ? (
          <div className="pscroll">
            <h2>{rv.discarded ? "Run Discarded" : "Nothing To Review"}</h2>
            {!rv.discarded ? <PlanResponseWorld review={planReview} /> : null}
            <p className="lm-lead">{rv.discarded ? `Nothing was executed and the PM was not told. The batch is kept on record, marked discarded. Run Analyze to make a new one for ${name}.` : rv.isFallbackBatch ? `No fallback trades are pending for ${name}. Start Analyze yourself if you want to retry the PM.` : `No trades are waiting on ${name}. Run Analyze to make a batch. Proposals land here undecided and nothing trades until you commit.`}</p>
            <button type="button" className="lm-btn" onClick={onClose}>Back To The Desk</button>
          </div>
        ) : slot === undefined ? (
          <div className="pscroll"><p className="lm-empty">Reading the batch…</p></div>
        ) : (
          <>
            <div className="pscroll">
              <h2>{title}</h2>
              <p className="lm-lead" style={{ marginTop: 2 }}>
                {name}
                {slot.timestamp ? `, proposed ${slot.timestamp.slice(11, 16)}` : ""}
                {mode !== "full" ? `, ${titleWords(mode)}` : ""}
              </p>
              {rv.isFallbackBatch ? (
                <p className="lm-warn" role="alert">
                  <b>PM Analysis Unavailable, This Is The Fallback</b>
                  The PM did not produce a valid plan. {rows.length ? "Only the protective-sell fallback produced proposals, so review them one by one." : "The protective-sell fallback produced none. This is not a PM decision to hold."} {fallbackReason || "The failure reason is being read from this run’s trace."}
                </p>
              ) : null}
              {rv.retryState?.status === "RETRYABLE" ? (
                <p className="lm-warn" role="status">
                  <b>Retrying This Batch, Attempt {rv.retryState.attempts}</b>
                  {rv.retryState.completed} {rv.retryState.completed === 1 ? "trade is" : "trades are"} done and can’t replay. {rv.retryState.remaining} {rv.retryState.remaining === 1 ? "remains" : "remain"}, and your decisions were kept. Arm again when you’re ready. Prices refresh at commit.
                </p>
              ) : null}
              <PlanResponseWorld review={planReview} />
              {thesisText ? (
                <>
                  <p className="lm-quote" style={{ margin: "8px 0 4px" }}>{thesisHead}</p>
                  {thesisRest ? (
                    <details className="lm-dt">
                      <summary>The PM’s Full Thesis</summary>
                      <p className="lm-quote" style={{ margin: "4px 0 8px" }}>{thesisRest}</p>
                    </details>
                  ) : null}
                </>
              ) : null}
              {!rv.executionOpen ? (
                <details className="lm-dt">
                  <summary>{rv.executionBlockedLabel}, Decide Now And Execute Later</summary>
                  <p className="lm-lead">Record decisions freely. They’re saved with the batch. Arm and Commit unlock when the execution window opens, and prices revalidate at commit.</p>
                </details>
              ) : rv.offSessionExecution ? (
                <details className="lm-dt">
                  <summary>{session} Execution Available</summary>
                  <p className="lm-lead">{rv.sessionStatus === "closed" ? "Fills use the latest one-minute market print and record its source, time and age." : "Fills use a fresh extended-hours quote if there is one, otherwise the last one-minute print. Older prints are labeled. Daily closes and model prices are never used."}</p>
                </details>
              ) : null}
              <div className="lm-stats" style={{ margin: "10px 0 2px" }}>
                {sells.length ? <div><b>{usd(totals.sellV)}</b><span>Proceeds{share(totals.sellV) ? `, ${share(totals.sellV)}` : ""}</span></div> : null}
                {buys.length ? <div><b>{usd(totals.buyV)}</b><span>Invested{share(totals.buyV) ? `, ${share(totals.buyV)}` : ""}</span></div> : null}
                {buys.length ? <div><b>{usd(totals.risk)}</b><span>If Every Stop Hits{share(totals.risk) ? `, ${share(totals.risk)}` : ""}</span></div> : null}
              </div>
              {sells.length ? (
                <>
                  <h3>Sells First</h3>
                  <p className="lm-lead" style={{ marginTop: 0 }}>They fund the buys.</p>
                  {sells.map(row)}
                </>
              ) : null}
              {buys.length ? (
                <>
                  <h3>Buys</h3>
                  {sells.length ? <p className="lm-lead" style={{ marginTop: 0 }}>Funded by the sells you approve.</p> : null}
                  {buys.map(row)}
                </>
              ) : null}
              {vetoed.length ? (
                <>
                  <h3>Validator Rejected</h3>
                  <p className="lm-lead" style={{ marginTop: 0 }}>These never reached you.</p>
                  {vetoed.map((v, i) => (
                    <div key={v.original.proposal_id ?? i} className="lm-rw">
                      <div className="hd" style={{ cursor: "default" }}>
                        <b>{v.original.ticker}</b>
                        <span className="m">{titleWords(v.original.action_type)} {num(v.original.shares)} At {money(v.original.price)}</span>
                        <em className="neg">Stopped</em>
                      </div>
                      <div className="bd">{v.ai_reasoning || v.original.reason || "No reason was recorded."}</div>
                    </div>
                  ))}
                </>
              ) : null}
            </div>
            <div className="lm-rfoot">
              {rv.previewError ? (
                <div className="lm-warn" role="alert">
                  <b>Feasibility Check Unavailable, Execution Stays Locked</b>
                  The engine’s check didn’t come back. Your decisions are saved, but execution won’t arm without a fresh check. {rv.previewError}
                </div>
              ) : !rv.feasible ? (
                <div className="lm-warn" role="alert">
                  <b>Infeasible, Execution Can’t Be Armed</b>
                  {rv.previewFresh && rv.preview && rv.preview.shortfall > 0 ? <div>Selected buys need {usd(rv.preview.shortfall)} more than cash plus selected sells.</div> : null}
                  {rv.previewFresh && rv.preview
                    ? rv.preview.decisions
                        .filter((x) => x.action_type === "BUY" && x.outcome !== "ACCEPT")
                        .map((x) => (
                          <div key={x.proposal_id}>
                            {x.ticker}: {num(x.requested_shares)} requested, {num(x.authorized_shares)} allowed. Limit: {x.reason_codes.map((c) => LIMIT_LABELS[c] ?? c.replaceAll("_", " ").toLowerCase()).join(", ") || "desk limit"}.
                          </div>
                        ))
                    : <div>The selected batch needs a sizing check first.</div>}
                  <div className="lm-acts" style={{ marginTop: 8 }}>
                    {rv.dependents.length ? (
                      <button type="button" className="lm-btn sm" onClick={() => dispatch({ type: "undecideMany", ids: buys.filter((b) => rv.dependents.includes(b.original.ticker)).map((b) => b.original.proposal_id) })}>
                        Mark {rv.dependents.join(", ")} Undecided
                      </button>
                    ) : null}
                    {rv.cutSells.length && rv.previewFresh && rv.preview && rv.preview.shortfall > 0 ? (
                      <button type="button" className="lm-btn sm" onClick={() => dispatch({ type: "reapproveSells", ids: sells.filter((s) => model.rows[s.original.proposal_id]?.decision === "reject").map((s) => s.original.proposal_id) })}>
                        Re-Approve Sells
                      </button>
                    ) : null}
                  </div>
                </div>
              ) : null}
              {confirmDiscard ? (
                <div className="lm-sub" role="alertdialog" aria-label="Discard this run">
                  <h3>Discard This Whole Run?</h3>
                  <p className="lm-lead">Every trade in this batch is thrown away and nothing executes. The PM is not told, and this can’t be undone. The batch stays on record, marked discarded.</p>
                  {rv.discardError ? <p className="lm-warn" role="alert"><b>The Run Was Not Discarded</b> {rv.discardError}</p> : null}
                  <div className="lm-acts">
                    <button type="button" className="lm-btn" disabled={rv.busy} onClick={() => setConfirmDiscard(false)}>Keep Reviewing</button>
                    <button
                      type="button"
                      className="lm-btn dan"
                      disabled={rv.busy}
                      onClick={async () => {
                        if (await rv.discardRun()) setConfirmDiscard(false);
                      }}
                    >
                      {rv.busy ? "Discarding…" : "Discard Run"}
                    </button>
                  </div>
                </div>
              ) : (
                <div className="lm-acts">
                  {bulkRows.length ? (
                    <button
                      type="button"
                      className="lm-btn"
                      disabled={locked || allAccepted}
                      onClick={() => {
                        play("approve");
                        dispatch({ type: "acceptAll", ids: bulkRows.map((r) => r.original.proposal_id) });
                      }}
                    >
                      {bulkRows.length < rows.length
                        ? allAccepted ? "Approved" : `Approve The ${bulkRows.length} Without Warnings`
                        : allAccepted ? "All Approved" : rows.length === 1 ? "Approve" : `Approve All ${rows.length}`}
                    </button>
                  ) : null}
                  <button type="button" className="lm-btn" disabled={locked || rv.devState != null} onClick={() => setConfirmDiscard(true)}>
                    Discard Run
                  </button>
                </div>
              )}
              <div className="lm-rown">
                <span>{d.decidedCount} Of {d.total} Decided</span>
                <span>Cash After <b className={rv.cashAfter < 0 ? "neg" : undefined}>{usd(rv.cashAfter)}</b></span>
              </div>
              {rv.feasible && !rv.previewError ? (
                <>
                  <div className="lm-rown">
                    <span>Arm Execution</span>
                    <button
                      type="button"
                      className={`lm-sw ${model.armed ? "on" : ""}`}
                      role="switch"
                      aria-checked={model.armed}
                      aria-label="Arm execution"
                      disabled={!d.allDecided || !rv.executionOpen || !rv.previewFresh || rv.busy}
                      style={!d.allDecided || !rv.executionOpen || !rv.previewFresh || rv.busy ? { opacity: 0.4, cursor: "default" } : undefined}
                      onClick={() => {
                        const next = !model.armed;
                        play(next ? "arm" : "disarm");
                        dispatch({ type: "arm", on: next });
                      }}
                    >
                      <i />
                    </button>
                  </div>
                  <button type="button" className={`lm-btn ${model.armed && rv.executionOpen ? "pri" : ""}`} disabled={!model.armed || !rv.executionOpen || rv.busy} onClick={rv.commit}>
                    {!rv.executionOpen
                      ? rv.executionBlockedLabel
                      : !d.allDecided
                        ? `Decide All ${d.total} To Enable Arming`
                        : rv.busy
                          ? "Committing…"
                          : model.armed
                            ? `Commit: ${d.approvedIds.length} Approved, ${d.rejectedCount} Rejected${d.passedIds.length ? `, ${d.passedIds.length} Passed` : ""}`
                            : "Arm Execution To Enable Commit"}
                  </button>
                  <p className="lm-note" style={{ margin: 0 }}>
                    {!rv.executionOpen
                      ? `${rv.executionMessage} Your decisions are saved and will be waiting.`
                      : rv.offSessionExecution
                        ? "Commit rechecks everything and writes the simulated ledger in one step. Closed-market fills use a timestamped market print, not a live quote."
                        : "Commit records approvals and rejections, rechecks everything, fills at live prices and writes the simulated ledger in one step."}
                  </p>
                </>
              ) : null}
            </div>
          </>
        )}
      </aside>
      {card && cardRow ? (
        <div
          className="lm-pcard"
          style={{ left: Math.max(12, Math.min(innerWidth - 500 - 272, card.x + card.r + 14)), top: Math.max(84, Math.min(innerHeight - 230, card.y - 60)) }}
          onMouseEnter={() => {
            cardHover.current = true;
            if (closeTimer.current) window.clearTimeout(closeTimer.current);
          }}
          onMouseLeave={() => {
            cardHover.current = false;
            setCard(null);
          }}
        >
          <b>{card.ticker}</b>
          <span>
            {rowFacts(cardRow).sell ? "Sell" : "Buy"} {num(rowFacts(cardRow).shares)} At {money(cardRow.original.price)}
          </span>
          {decisionButtons(cardRow, true)}
        </div>
      ) : null}
    </>
  );
}

function ExecResult({ pid, name, mode, result, rejectedN, passedN, approvedN, onBack }: { pid: string; name: string; mode: AnalysisMode; result: { status: number; body: ExecuteResult & { detail?: string } }; rejectedN: number; passedN: number; approvedN: number; onBack(): void }) {
  const { status, body } = result;
  const journalOn = deskJournalOn(usePortfolioConfig(pid).data);
  const dispo = executionDisposition(status, body.executed ?? 0, approvedN, { retryable: body.retryable, blocked: body.blocked });
  if (status >= 400 || status === 0)
    return (
      <div className="pscroll">
        <h2>Execute Failed</h2>
        <p className="lm-lead">{name}</p>
        <p className="lm-warn" role="alert"><b>Nothing Was Recorded</b> {body.detail ?? body.message ?? `The server answered ${status}.`}</p>
        <a className="lm-btn" href={to.fleet} style={{ textDecoration: "none" }}>Back To Home</a>
      </div>
    );
  if (body.blocked)
    return (
      <div className="pscroll">
        <h2>Execution Blocked</h2>
        <p className="lm-lead">{name}</p>
        <p className="lm-warn"><b>{titleWords(body.blocked_reason ?? body.market_status ?? "market closed")}</b> {body.message ?? "The batch was restored. Your decisions are saved and will be waiting."}</p>
        <button type="button" className="lm-btn" onClick={onBack}>Back To The Desk</button>
      </div>
    );
  const fills = body.transactions ?? [];
  const drops = body.execution_summary?.dropped ?? [];
  const allDropped = fills.length === 0;
  const partial = drops.length > 0 || fills.length < approvedN;
  const retryN = body.retryable_proposal_ids?.length ?? 0;
  const head = body.retryable && allDropped ? `0 Of ${approvedN} Executed, Can Be Retried` : allDropped ? `0 Of ${approvedN} Executed` : partial ? `${fills.length} Of ${approvedN} Executed${body.retryable ? `, ${retryN} Kept` : ""}` : `${fills.length} Filled`;
  return (
    <>
      <div className="pscroll" aria-live="polite">
        <h2>{head}</h2>
        <p className="lm-lead">{name}, {titleWords(dispo.label)}</p>
        {fills.length ? (
          <table className="lm-tb">
            <thead><tr><th>Trade</th><th className="r">Shares</th><th className="r">Price</th><th className="r">Value</th></tr></thead>
            <tbody>
              {fills.map((t) => (
                <tr key={t.transaction_id} title={quoteProvenanceLabel(t.quote_provenance) ?? undefined}>
                  <td>{t.action === "SELL" ? "Sell" : "Buy"} {t.ticker}</td>
                  <td className="r">{num(t.shares)}</td>
                  <td className="r">{money(t.price)}</td>
                  <td className="r">{usd(t.total_value)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        ) : null}
        {drops.length ? (
          <>
            <h3>Not Filled</h3>
            {drops.map((x, i) => (
              <p key={x.ticker + i} className="lm-warn">
                <b>{x.action_type ? `${titleWords(x.action_type)} ` : ""}{x.ticker}, {x.retryable ? "Can Be Retried" : "Dropped"}</b> {x.reason || titleWords(x.dropped_at ?? "validation")}
              </p>
            ))}
          </>
        ) : null}
        <p className="lm-lead" style={{ marginTop: 12 }}>
          {fills.length} simulated {fills.length === 1 ? "fill" : "fills"} on the desk’s ledger. MCR trades a simulated book, so no brokerage order exists.
          {drops.length ? " Each line not filled keeps its proposal ID and reason, and nothing was recorded for it." : ""}
          {rejectedN ? ` Your ${rejectedN} ${rejectedN === 1 ? "rejection" : "rejections"} went to the record with reasons.` : ""}
          {passedN ? ` Your ${passedN} ${passedN === 1 ? "pass" : "passes"} stayed with you, and the PM was not told.` : ""}
        </p>
        <p className="lm-lead">
          {closeoutLine(body.retryable, journalOn)}
        </p>
      </div>
      <div className="lm-foot">
        {body.retryable ? (
          <>
            <a className="lm-btn" href={to.desk(pid)} style={{ textDecoration: "none" }}>View The Book</a>
            <a
              className="lm-btn pri"
              href={to.review(pid, undefined, mode)}
              style={{ textDecoration: "none" }}
              onClick={(e) => {
                e.preventDefault();
                location.reload();
              }}
            >
              Retry Kept Proposals
            </a>
          </>
        ) : (
          <>
            <a className="lm-btn" href={to.commands(pid)} style={{ textDecoration: "none" }}>New Analyze</a>
            <a className="lm-btn pri" href={to.desk(pid)} style={{ textDecoration: "none" }}>View The Updated Book</a>
          </>
        )}
      </div>
    </>
  );
}

function ConflictResult({ pid, name, detail }: { pid: string; name: string; detail?: string }) {
  return (
    <>
      <div className="pscroll">
        <h2>Slot Claimed Elsewhere</h2>
        <p className="lm-lead">{name}</p>
        <p className="lm-warn" role="alert"><b>Nothing Was Double-Executed</b> Another screen claimed this batch first. Only one execution can win, and it wasn’t this one. Your decisions here were replaced. {detail ?? ""}</p>
        <p className="lm-lead">The winning fills are on the ledger and in the decision trace. To change anything, run a new Analyze.</p>
      </div>
      <div className="lm-foot">
        <a className="lm-btn" href={to.fleet} style={{ textDecoration: "none" }}>Back To Home</a>
        <a className="lm-btn pri" href={to.desk(pid)} style={{ textDecoration: "none" }}>View The Executed Book</a>
      </div>
    </>
  );
}
