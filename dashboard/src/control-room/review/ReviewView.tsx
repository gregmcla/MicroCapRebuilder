/** Trade Review — the decision protocol (spec §3) and result semantics (spec §4).
 *  Undecided by default · reject needs a reason · pass needs none and the PM
 *  is never told · Discard Run throws the whole batch away · Arm Execution gates on
 *  every line decided AND engine-truth subset feasibility (POST /execute/preview)
 *  · the backend execution window blocks fills, not decision-making · two-phase
 *  Arm Execution (reversible) → Commit Execution (not). */

import { useIsPhone } from "../phone/useIsPhone";
import { useState } from "react";
import {
  useObligations,
  useStatusVector,
  useDecisionsRecent,
  useFactorEfficacy,
  useLatestCall,
  usePortfolioConfig,
} from "../lib/hooks";
import type {
  ExecuteResult,
  QuoteProvenance,
  ReviewedAction,
} from "../lib/types";
import { age, num, usd } from "../lib/format";
import { deskCodes } from "../lib/derive";
import FocusTile from "../desk/FocusTile";
import DnaBlock from "../desk/DnaBlock";
import { DESK_HUES } from "../fleet/homeModel";
import "../desk/desk-glass.css";
import ProposalRow from "./ProposalRow";
import FeasibilityDetails from "./FeasibilityDetails";
import {
  deskJournalOn,
  derive,
  executionDisposition,
  isWarned,
  quoteProvenanceLabel,
} from "./state";
import { useTradeReview, type DevState } from "./useTradeReview";
import { to, type AnalysisMode } from "../router";
import { play } from "../../lib/sounds";
import AnalysisFallbackNotice from "../observatory/AnalysisFallbackNotice";
import PlanResponse from "./PlanResponse";
import { flagsByProposal } from "./planReview";

const DEV_STATES: Array<[string, string]> = [
  ["", "LIVE"],
  ["decided", "ALL DECIDED"],
  ["infeasible", "INFEASIBLE"],
  ["closed", "MARKET CLOSED"],
  ["executed", "PARTIAL FILL"],
  ["alldrops", "RETRYABLE ZERO-FILL"],
  ["conflict", "CONFLICT"],
  ["fallback", "FALLBACK"],
];

const MODE_LABEL: Record<AnalysisMode, string> = {
  full: "Full analyze",
  buys_only: "Buys only",
  sells_only: "Sells only",
};

export default function ReviewView({
  pid,
  urlState,
  mode,
}: {
  pid: string;
  urlState: string | null;
  mode: AnalysisMode;
}) {
  const phone = useIsPhone();

  const { data: vector } = useStatusVector();
  const { data: efficacy } = useFactorEfficacy(pid);
  const { data: recent } = useDecisionsRecent(pid);
  const { data: latestCall } = useLatestCall(pid);
  const { data: obligations } = useObligations();
  const {
    devState, overview, state, slot, rows, sells, buys, vetoed, retryState, model, dispatch, busy, result, d,
    preview, previewFresh, previewError, feasible, dependents, cutSells, fallbackReason,
    sessionStatus, offSessionExecution, executionOpen, executionMessage, executionSessionLabel, executionBlockedLabel,
    isFallbackBatch, committed, isConflict, locked, proceeds, cost, cashAfter, commit,
    discardRun, discardError, discarded,
  } = useTradeReview(pid, urlState, mode);

  const summary = overview?.portfolios?.find((p) => p.id === pid);
  const [expanded, setExpanded] = useState<Record<string, boolean>>({});
  const [confirmDiscard, setConfirmDiscard] = useState(false);

  /* ---------- the desk beside the review ---------- */
  const noBatch = slot !== undefined && rows.length === 0;
  const name = summary?.name ?? pid;
  const inRotation = (overview?.portfolios ?? []).filter(
    (p) => p.status !== "retired" && p.status !== "paused",
  );
  const codes = deskCodes(inRotation.map((p) => p.id));
  const status = (vector?.desks ?? []).find((s) => s.portfolio_id === pid);
  const lastCycle = Array.isArray(recent) && recent.length ? recent[0] : undefined;
  const hue = DESK_HUES[Math.max(0, inRotation.findIndex((p) => p.id === pid)) % DESK_HUES.length];
  // Only the thesis written for this batch: a newer or older run's thesis
  // must never sit above these trades.
  const batchThesis =
    slot?.trace_id && latestCall?.trace_id === slot.trace_id ? (latestCall.thesis ?? "").trim() : "";
  const planReview = slot?.operator_plan ?? null;
  const planFlags = flagsByProposal(planReview);
  // Warned trades are left out of accept-all: each needs its own decision.
  const bulkRows = rows.filter((r) => !isWarned(r));
  const bulkAccepted = bulkRows.every((r) => model.rows[r.original.proposal_id]?.decision === "accept");
  const flagsFor = (r: ReviewedAction) => [...(r.warnings ?? []), ...(planFlags.get(r.original.proposal_id) ?? [])];
  const pendingObligation = (obligations?.items ?? []).find(
    (o) => o.kind === "pending_batch" && o.portfolio_id === pid,
  );

  return (
    <div className="frame">
      {phone ? (
        // The phone stacks the review first; the desk is a tap away.
        <main className="ctxcol" aria-label="Portfolio context" />
      ) : (
        <main className="deskfield grid-focus review-desk" aria-label={`Portfolio — ${name}`}>
          {summary && state ? (
            <FocusTile
              summary={summary}
              state={state}
              status={status}
              code={codes[pid] ?? ""}
              efficacy={efficacy}
              lastCycle={lastCycle}
              totalTrades={state.transactions?.length ?? null}
              hue={hue}
            />
          ) : (
            <div className="tile focus" style={{ alignItems: "center", justifyContent: "center" }}>
              <span style={{ color: "var(--ink-3)", fontSize: 12 }}>Loading the book…</span>
            </div>
          )}
          {import.meta.env.DEV ? (
            <div className="statechips" aria-label="Dev state gallery (display-only)">
              {DEV_STATES.map(([s, l]) => (
                <a
                  key={l}
                  className={(urlState ?? "") === s ? "on" : ""}
                  href={to.review(pid, s || undefined, mode)}
                >
                  {l}
                </a>
              ))}
            </div>
          ) : null}
        </main>
      )}

      <aside className="dock wide" aria-label="Trade Review">
        {/* head */}
        {isConflict ? (
          <div className="dockhead">
            <h2>Result — {name}</h2>
            <span className="count fault">SLOT CLAIMED ELSEWHERE</span>
            {slot?.trace_id ? <span className="when">cycle …{slot.trace_id.slice(-4)}</span> : null}
          </div>
        ) : committed ? (
          <ResultHead name={name} result={result} devState={devState} rows={rows} d={d} />
        ) : (
          <div className="dockhead">
            <h2>Trade Review — {name}</h2>
            <span className={"count" + (d.allDecided ? " done" : "")}>
              {noBatch ? "NO PENDING TRADES" : `${d.decidedCount} OF ${d.total} DECIDED`}
            </span>
            <span className="when">{MODE_LABEL[mode]}</span>
            {!noBatch ? (
              <span className="when">
                {slot?.timestamp ? `proposed ${slot.timestamp.slice(11, 16)}` : ""}
                {offSessionExecution
                  ? ` · ${executionSessionLabel}`
                  : !executionOpen
                    ? " · unavailable"
                  : pendingObligation?.age_s != null
                    ? ` · waiting ${age(pendingObligation.age_s)}`
                    : ""}
              </span>
            ) : null}
          </div>
        )}

        <div className="dockbody">
          {isFallbackBatch && !committed && <AnalysisFallbackNotice reason={fallbackReason} hasProposals={rows.length > 0} />}
          {devState && (devState === "executed" || devState === "alldrops" || devState === "conflict") ? (
            <div className="statebanner warned">
              <b>DEV PREVIEW — simulated display state</b>
              This is a display-state preview of the result surface. Nothing was executed and no
              record exists.
            </div>
          ) : null}
          {isConflict ? (
            <ConflictPanel pid={pid} name={name} detail={result?.body?.detail} />
          ) : committed ? (
            <ResultPanel result={result} devState={devState} rows={rows} d={d} pid={pid} mode={mode} />
          ) : noBatch ? (
            <>
            {!discarded ? <PlanResponse review={planReview} /> : null}
            <p className="docknote" style={{ fontSize: 12 }}>
              {discarded ? `The run was discarded. Nothing was executed, and the PM was not told. Run Analyze to produce a new batch for ${name}.` : isFallbackBatch ? `No fallback trades are pending for ${name}. Analyze must be started manually if you choose to retry the PM call.` : `No proposed trades are pending for ${name}. Run Analyze to produce a batch — proposals land here undecided, and nothing trades until you commit.`}
            </p>
            </>
          ) : (
            <>
              {retryState?.status === "RETRYABLE" ? (
                <div className="statebanner warned" role="status">
                  <b>Retryable execution batch · attempt {retryState.attempts}</b>
                  {retryState.completed} trade{retryState.completed === 1 ? "" : "s"} already
                  completed and cannot replay. {retryState.remaining} unfilled proposal
                  {retryState.remaining === 1 ? " remains" : "s remain"}; your decisions survived.
                  Re-arm when you are ready to refresh observed prices and retry.
                </div>
              ) : null}
              <PlanResponse review={planReview} />
              {batchThesis && !isFallbackBatch ? (
                <DnaBlock className="review-thesis" label="PM's thesis" text={batchThesis} />
              ) : null}
              {!executionOpen ? (
                <details className="review-session">
                  <summary>{executionBlockedLabel} — decide now, execute later</summary>
                  <p>
                    Record decisions freely; they are saved with the batch. Arm Execution and Commit
                    Execution unlock when the execution window opens; prices revalidate at commit
                    either way.
                  </p>
                </details>
              ) : offSessionExecution ? (
                <details className="review-session">
                  <summary>
                    {executionSessionLabel === "market closed" ? "Market closed" : `${executionSessionLabel[0].toUpperCase()}${executionSessionLabel.slice(1)}`}{" "}
                    execution available
                  </summary>
                  <p>
                    {sessionStatus === "closed"
                      ? "Fills use the latest bounded one-minute market observation and record its source, timestamp, session, and age."
                      : "Fills prefer a fresh uncached extended-hours quote, then use the bounded last-observed one-minute fallback. Older observations are explicitly labeled; daily closes and model prices stay forbidden."}
                  </p>
                </details>
              ) : null}
              <div className="reviewtools">
                {sells.length ? (
                  <span className="groupmicro" style={{ margin: 0 }}>
                    Sells first — they fund the buys
                  </span>
                ) : null}
                <div className="review-batch-actions">
                  {bulkRows.length ? (
                    <button
                      type="button"
                      className="acceptall"
                      aria-label={
                        bulkRows.length < d.total
                          ? `Accept the ${bulkRows.length} proposed trades without warnings`
                          : `Accept all ${d.total} proposed trades`
                      }
                      disabled={locked || bulkAccepted}
                      onClick={() => {
                        play("approve");
                        dispatch({
                          type: "acceptAll",
                          ids: bulkRows.map((row) => row.original.proposal_id),
                        });
                      }}
                    >
                      {bulkAccepted
                        ? bulkRows.length < d.total ? "Accepted ✓" : "All accepted ✓"
                        : bulkRows.length < d.total
                          ? `Accept the other ${bulkRows.length}`
                          : `Accept all ${d.total}`}
                    </button>
                  ) : null}
                  <button
                    type="button"
                    className="expandall"
                    onClick={() =>
                      setExpanded((e) =>
                        Object.keys(e).length
                          ? {}
                          : Object.fromEntries(rows.map((r) => [r.original.proposal_id, true])),
                      )
                    }
                  >
                    {Object.keys(expanded).length ? "collapse all rationale" : "expand all rationale"}
                  </button>
                  <button
                    type="button"
                    className="discardrun"
                    disabled={locked || devState != null}
                    onClick={() => setConfirmDiscard(true)}
                  >
                    Discard Run
                  </button>
                </div>
              </div>
              {confirmDiscard ? (
                <div className="discard-confirm" role="alertdialog" aria-label="Discard this run">
                  <b>Discard this whole run?</b>
                  Every proposal in this batch is thrown away and nothing executes. The PM is not told,
                  and this cannot be undone. The batch is kept on record, marked discarded.
                  {discardError ? <p role="alert">Could not discard: {discardError}</p> : null}
                  <div className="discard-actions">
                    <button
                      type="button"
                      className="discardrun"
                      disabled={busy}
                      onClick={async () => {
                        if (await discardRun()) setConfirmDiscard(false);
                      }}
                    >
                      {busy ? "Discarding…" : "Discard Run"}
                    </button>
                    <button type="button" className="expandall" disabled={busy} onClick={() => setConfirmDiscard(false)}>
                      Keep Reviewing
                    </button>
                  </div>
                </div>
              ) : null}
              {sells.length ? (
                <div className="proplist">
                  {sells.map((r) => (
                    <ProposalRow
                      key={r.original.proposal_id}
                      r={r}
                      row={model.rows[r.original.proposal_id]}
                      locked={locked}
                      dependent={false}
                      fundCut={
                        !feasible &&
                        model.rows[r.original.proposal_id]?.decision === "reject"
                      }
                      expanded={!!expanded[r.original.proposal_id]}
                      onToggleWhy={() =>
                        setExpanded((e) => ({
                          ...e,
                          [r.original.proposal_id]: !e[r.original.proposal_id],
                        }))
                      }
                      dispatch={dispatch}
                      phone={phone}
                      planFlags={flagsFor(r)}
                    />
                  ))}
                </div>
              ) : null}
              {buys.length ? (
                <>
                  <div className="groupmicro">Buys — funded by the sells you approve</div>
                  <div className="proplist">
                    {buys.map((r) => (
                      <ProposalRow
                        key={r.original.proposal_id}
                        r={r}
                        row={model.rows[r.original.proposal_id]}
                        locked={locked}
                        dependent={
                          !feasible &&
                          model.rows[r.original.proposal_id]?.decision === "accept" &&
                          dependents.includes(r.original.ticker)
                        }
                        fundCut={false}
                        expanded={!!expanded[r.original.proposal_id]}
                        onToggleWhy={() =>
                          setExpanded((e) => ({
                            ...e,
                            [r.original.proposal_id]: !e[r.original.proposal_id],
                          }))
                        }
                        dispatch={dispatch}
                        phone={phone}
                        planFlags={flagsFor(r)}
                      />
                    ))}
                  </div>
                </>
              ) : null}
              {vetoed.length ? (
                <div className="quarantined">
                  <b style={{ color: "var(--ink-2)" }}>Validator-rejected, never reached you:</b>{" "}
                  {vetoed.map((v, i) => (
                    <span key={v.original.proposal_id ?? i}>
                      {i > 0 ? " · " : " "}
                      <span className="mono">
                        {v.original.ticker} {v.original.action_type} {num(v.original.shares)} @{" "}
                        {usd(v.original.price, { cents: true })}
                      </span>
                    </span>
                  ))}
                  . On record with stable IDs.
                </div>
              ) : null}
            </>
          )}
        </div>

        {/* footer: meters + blocker | arm/commit */}
        {!committed && !isConflict && !noBatch ? (
          <div className="dockfoot">
            <div className="decidebar">
              <span className="lbl">
                {d.decidedCount}/{d.total} decided
              </span>
              <span className="track">
                <span className="seg-a" style={{ width: d.total ? `${(d.approvedIds.length / d.total) * 100}%` : 0 }}></span>
                <span className="seg-r" style={{ width: d.total ? `${(d.rejectedCount / d.total) * 100}%` : 0 }}></span>
              </span>
              <span className="lbl">
                {d.approvedIds.length}✓ {d.rejectedCount}✕
                {d.passedIds.length ? ` ${d.passedIds.length} passed` : ""}
              </span>
              <span className="lbl" style={{ marginLeft: 8 }}>
                sells <b className="pos">+{usd(proceeds, { compact: true })}</b> · buys{" "}
                <b className="neg">−{usd(cost, { compact: true })}</b> · cash after{" "}
                <b className={cashAfter < 0 ? "neg" : ""} style={{ fontSize: 12.5 }}>
                  {usd(cashAfter)}
                </b>
              </span>
            </div>
            {previewError ? (
              <div className="blocker" role="alert">
                <b>Feasibility check unavailable — execution remains locked</b>
                <p>
                  The engine preview did not return successfully. Your decisions are still saved,
                  but this console will not arm execution without a fresh feasibility result.
                </p>
                <p>{previewError}</p>
              </div>
            ) : !feasible ? (
              <div className="blocker" role="alert">
                <b>✕ Infeasible — execution cannot be armed</b>
                <FeasibilityDetails preview={previewFresh ? preview : null} />
                <div className="fixbtns">
                  {dependents.length ? (
                    <button
                      onClick={() =>
                        dispatch({
                          type: "undecideMany",
                          ids: buys
                            .filter((b) => dependents.includes(b.original.ticker))
                            .map((b) => b.original.proposal_id),
                        })
                      }
                    >
                      MARK {dependents.join(" + ")} UNDECIDED
                    </button>
                  ) : null}
                  {cutSells.length && previewFresh && preview!.shortfall > 0 ? (
                    <button
                      onClick={() =>
                        dispatch({
                          type: "reapproveSells",
                          ids: sells
                            .filter((s) => model.rows[s.original.proposal_id]?.decision === "reject")
                            .map((s) => s.original.proposal_id),
                        })
                      }
                    >
                      RE-APPROVE THE REJECTED SELL{cutSells.length > 1 ? "S" : ""}
                    </button>
                  ) : null}
                </div>
                <p style={{ marginTop: 6, color: "var(--ink-3)" }}>
                  This console never sends a batch the engine would have to shrink behind your back.
                </p>
              </div>
            ) : (
              <>
                <div className="armrow">
                  <div className="armswitch">
                    ARM EXECUTION{" "}
                    <button
                      className={"switch" + (model.armed ? " on" : "")}
                      role="switch"
                      aria-checked={model.armed}
                      aria-label="Arm execution"
                      onClick={() => {
                        const next = !model.armed;
                        play(next ? "arm" : "disarm");
                        dispatch({ type: "arm", on: next });
                      }}
                      disabled={!d.allDecided || !executionOpen || !previewFresh || busy}
                    ></button>
                  </div>
                  <button
                    className={
                      "commitbtn" + (!executionOpen ? " blocked" : model.armed ? " armed pulse" : "")
                    }
                    disabled={!model.armed || !executionOpen || busy}
                    onClick={commit}
                  >
                    {!executionOpen
                      ? `⏸ ${executionBlockedLabel}`
                      : !d.allDecided
                        ? `Decide all ${d.total} to enable arming`
                        : busy
                          ? "Committing…"
                          : model.armed
                            ? `Commit execution — ${d.approvedIds.length} · reject ${d.rejectedCount}${d.passedIds.length ? ` · pass ${d.passedIds.length}` : ""}`
                            : "Arm execution to enable commit"}
                  </button>
                </div>
                <p className="docknote">
                  {!executionOpen
                    ? `${executionMessage} Decisions are recorded with the batch and will be waiting.`
                    : offSessionExecution
                      ? "Commit revalidates under lock and writes the simulated ledger atomically. Closed-market fills use a timestamped observed market print, not a live quote."
                      : "Commit writes approvals and rejections to the record, revalidates under lock, fills at live prices, writes the simulated ledger atomically. Passes stay with you; the PM is not told."}
                </p>
              </>
            )}
          </div>
        ) : null}
      </aside>
    </div>
  );
}

/* ---------- result rendering (spec §4) ---------- */

function dispositionOf(
  result: { status: number; body: ExecuteResult } | null,
  devState: DevState,
  totalApproved: number,
): { label: string; cls: string } {
  if (devState === "alldrops") return { label: "RETRYABLE", cls: "mixed" };
  if (devState === "executed") return { label: "PARTIALLY_FILLED", cls: "mixed" };
  const body = result?.body;
  return executionDisposition(
    result?.status ?? 0,
    body?.executed ?? 0,
    totalApproved,
    { retryable: body?.retryable, blocked: body?.blocked },
  );
}

function ResultHead({
  name,
  result,
  devState,
  rows,
  d,
}: {
  name: string;
  result: { status: number; body: ExecuteResult } | null;
  devState: DevState;
  rows: ReviewedAction[];
  d: ReturnType<typeof derive>;
}) {
  const total = devState ? rows.length : d.approvedIds.length;
  const dispo = dispositionOf(result, devState, total);
  return (
    <div className="dockhead">
      <h2>Result — {name}</h2>
      <span className={"dispo " + dispo.cls}>{dispo.label}</span>
      <span className="when">
        {dispo.label === "RETRYABLE" ? "attempted" : "executed"}{" "}
        {new Intl.DateTimeFormat("en-US", {
          timeZone: "America/New_York",
          hour12: false,
          hour: "2-digit",
          minute: "2-digit",
        }).format(new Date())}
      </span>
    </div>
  );
}

function ResultPanel({
  result,
  devState,
  rows,
  d,
  pid,
  mode,
}: {
  result: { status: number; body: ExecuteResult & { detail?: string } } | null;
  devState: DevState;
  rows: ReviewedAction[];
  d: ReturnType<typeof derive>;
  pid: string;
  mode: AnalysisMode;
}) {
  // The backend writes a journal only for desks with journal_enabled on, so the
  // closing lines name the journal only when this desk has one.
  const journalOn = deskJournalOn(usePortfolioConfig(pid).data);
  /* dev display states synthesize CLEARLY-LABELED display rows from the real batch */
  if (devState === "alldrops") {
    return (
      <div className="execresult bad">
        <h3>0 of {rows.length} executed — batch remains retryable</h3>
        {rows.map((v, i) => (
          <div key={v.original.proposal_id} className="fr dropped reveal" style={{ animationDelay: `${i * 55}ms` }}>
            <span>
              {v.original.action_type} {num(v.original.shares)} {v.original.ticker}
            </span>
            <span className="st">RETRYABLE · price_validation</span>
          </div>
        ))}
        <p className="note">
          Cross-source quote confirmation failed. <b>No simulated fills were recorded; the ledger is untouched.</b>{" "}
          Every retained proposal keeps its immutable ID and{" "}
          <span className="mono" style={{ fontSize: 10.5 }}>dropped_at=price_validation</span>. The PM
          remains in this cycle.
        </p>
        <p className="note">
          <b>Slot: retained · state RETRYABLE.</b> Decisions survive, the{" "}
          {journalOn === false ? "evaluation cycle remains" : journalOn === true ? "journal and evaluation cycle remain" : "evaluation cycle remains"}{" "}
          open, and no completed fill can replay.
        </p>
        <div className="nextaction">
          <a href={to.review(pid)} onClick={(event) => {
            event.preventDefault();
            window.location.reload();
          }}>RETRY RETAINED PROPOSALS →</a>
          <a href={to.fleet}>BACK TO FLEET</a>
        </div>
      </div>
    );
  }
  if (devState === "executed") {
    const pool = rows;
    const dropped = pool.length > 1 ? pool[pool.length - 1] : null;
    const fills = pool.filter((v) => v !== dropped);
    return (
      <FillList
        fills={fills.map((v) => ({
          action: v.original.action_type,
          shares: v.original.shares,
          ticker: v.original.ticker,
          price: v.original.price,
          tx: v.original.proposal_id.slice(0, 8),
        }))}
        drops={
          dropped
            ? [
                {
                  ticker: dropped.original.ticker,
                  action_type: dropped.original.action_type,
                  shares: dropped.original.shares,
                  reason: "quotes diverged 5.2%",
                  dropped_at: "price_validation",
                },
              ]
            : []
        }
        rejectedN={0}
        totalApproved={pool.length}
        pid={pid}
        mode={mode}
      />
    );
  }

  const body = result?.body;
  if (!body) return null;
  if (result!.status >= 400) {
    return (
      <div className="statebanner blocked dominant" role="alert">
        <b>Execute failed — nothing was recorded</b>
        {body.detail ?? body.message ?? `HTTP ${result!.status}`}
        <div className="nextaction" style={{ marginTop: 10 }}>
          <a href={to.fleet}>BACK TO FLEET</a>
        </div>
      </div>
    );
  }
  if (body.blocked) {
    return (
      <div className="statebanner calm">
        <b>⏸ Execution blocked — {body.blocked_reason ?? body.market_status ?? "market closed"}</b>
        {body.message ?? "The batch was restored; your decisions are saved and will be waiting."}
      </div>
    );
  }
  const txns = body.transactions ?? [];
  const drops = body.execution_summary?.dropped ?? [];
  return (
    <FillList
      fills={txns.map((t) => ({
        action: t.action,
        shares: t.shares,
        ticker: t.ticker,
        price: t.price,
        tx: t.transaction_id,
        quote: t.quote_provenance,
      }))}
      drops={drops}
      rejectedN={d.rejectedCount}
      passedN={d.passedIds.length}
      totalApproved={d.approvedIds.length}
      pid={pid}
      mode={mode}
      retryable={body.retryable}
      retryableCount={body.retryable_proposal_ids?.length ?? 0}
    />
  );
}

function FillList({
  fills,
  drops,
  rejectedN,
  passedN = 0,
  totalApproved,
  pid,
  mode,
  retryable = false,
  retryableCount = 0,
}: {
  fills: Array<{
    action: string;
    shares: number;
    ticker: string;
    price: number;
    tx: string;
    quote?: QuoteProvenance | null;
  }>;
  drops: Array<{
    ticker: string;
    reason: string;
    dropped_at?: string;
    action_type?: string;
    shares?: number;
    retryable?: boolean;
    retry_reason?: string | null;
  }>;
  rejectedN: number;
  passedN?: number;
  totalApproved: number;
  pid: string;
  mode: AnalysisMode;
  retryable?: boolean;
  retryableCount?: number;
}) {
  const journalOn = deskJournalOn(usePortfolioConfig(pid).data);
  const partial = drops.length > 0 || fills.length < totalApproved;
  const allDropped = fills.length === 0;
  return (
    <div className={"execresult" + (allDropped ? " bad" : "")}>
      <h3>
        {retryable && allDropped
          ? `0 of ${totalApproved} executed — batch remains retryable`
          : allDropped
            ? `0 of ${totalApproved} executed — every order reached a terminal drop`
          : partial
            ? `Partial — ${fills.length} of ${totalApproved} executed${retryable ? ` · ${retryableCount} retained` : ""}`
            : `Full — ${fills.length} of ${fills.length} executed`}
      </h3>
      {fills.map((f, i) => (
        <div key={f.tx} className="fr reveal" style={{ animationDelay: `${i * 65}ms` }}>
          <span>
            {f.action} {num(f.shares)} {f.ticker} @ {usd(f.price, { cents: true })}
          </span>
          <span className="st">
            RECORDED · txn {f.tx}
            {quoteProvenanceLabel(f.quote) ? ` · ${quoteProvenanceLabel(f.quote)}` : ""}
          </span>
        </div>
      ))}
      {drops.map((dr, i) => (
        <div
          key={dr.ticker + i}
          className="fr dropped reveal"
          style={{ animationDelay: `${(fills.length + i) * 65}ms` }}
        >
          <span>
            {dr.action_type ?? ""} {dr.shares ? num(dr.shares) : ""} {dr.ticker}
          </span>
          <span className="st">
            {dr.retryable ? "Retryable" : "Dropped"} · {dr.dropped_at ?? "validation"}
            {dr.reason ? ` — ${dr.reason}` : ""}
          </span>
        </div>
      ))}
      <p className="note">
        {fills.length} <b>simulated fills</b> on the portfolio ledger — MCR trades a simulated book;
        no brokerage order exists anywhere.
        {drops.length
          ? ` Each dropped line keeps its proposal ID and drop reason; nothing was recorded for it.`
          : ""}
        {rejectedN
          ? ` Your ${rejectedN} reject${rejectedN > 1 ? "s" : ""} went to the record with reasons.`
          : ""}
        {passedN
          ? ` Your ${passedN} pass${passedN > 1 ? "es" : ""} stayed with you; the PM was not told.`
          : ""}
      </p>
      {retryable ? (
        <>
          <p className="note">
            <b>Slot: retained · state RETRYABLE.</b> Operator decisions survived.{" "}
            {journalOn === true
              ? "Journal finalization and evaluation closure are"
              : "Evaluation closure is"}{" "}
            deferred until the retained batch resolves.{journalOn === false ? " The journal is off for this desk." : ""}{" "}
            Any completed fills are durable and excluded from the retry slot, so they cannot replay.
          </p>
          <div className="nextaction">
            <a href={to.review(pid, undefined, mode)} onClick={(event) => {
              event.preventDefault();
              window.location.reload();
            }}>RETRY RETAINED PROPOSALS →</a>
            {fills.length ? <a href={to.desk(pid)}>VIEW COMPLETED FILLS</a> : null}
          </div>
        </>
      ) : (
        <>
          <p className="note">
            <b>
              Slot: consumed · disposition{" "}
              {allDropped ? "EXECUTION_DROPPED" : partial ? "PARTIALLY_FILLED" : "FILLED"}.
            </b>{" "}
            {journalOn === true
              ? "Journal finalization queued from the terminal result; evaluation events appended."
              : journalOn === false
                ? "Evaluation events appended. The journal is off for this desk, so no journal entry is queued."
                : "Evaluation events appended."}
          </p>
          <div className="nextaction">
            <a href={to.desk(pid)}>VIEW THE UPDATED BOOK →</a>
            <a href={to.commands(pid)}>NEW ANALYZE</a>
          </div>
        </>
      )}
    </div>
  );
}

function ConflictPanel({ pid, name, detail }: { pid: string; name: string; detail?: string }) {
  return (
    <>
      <div className="statebanner blocked dominant">
        <b>409 — Execute conflict · nothing was double-executed</b>
        This batch was claimed by another surface. Slot claims are atomic — exactly one execution can
        win, and it was not this view. Your decisions here were <b>superseded</b>; nothing was sent
        twice.
        {detail ? (
          <>
            {" "}
            <span className="mono" style={{ fontSize: 10.5 }}>{detail}</span>
          </>
        ) : null}
      </div>
      <div className="execresult plain" style={{ marginTop: 12 }}>
        <h3>The executed record is the portfolio&rsquo;s truth now</h3>
        <p className="note">
          This page was a stale draft of it. The winning claim&rsquo;s fills are on the ledger and in
          the decision trace. To change anything, run a new Analyze — a new cycle gets a new trace.
        </p>
        <div className="nextaction">
          <a href={to.desk(pid)}>VIEW {name} — THE EXECUTED BOOK →</a>
          <a href={to.fleet}>BACK TO FLEET</a>
        </div>
      </div>
    </>
  );
}
