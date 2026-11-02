/** Trade Review — the decision protocol (spec §3) and result semantics (spec §4).
 *  Undecided by default · reject needs a reason · Arm Execution gates on
 *  every line decided AND engine-truth subset feasibility (POST /execute/preview)
 *  · the backend execution window blocks fills, not decision-making · two-phase
 *  Arm Execution (reversible) → Commit Execution (not). */

import { useQueryClient } from "@tanstack/react-query";
import { useIsPhone } from "../phone/useIsPhone";
import { useCallback, useEffect, useMemo, useReducer, useRef, useState } from "react";
import { crApi } from "../lib/api";
import {
  useDeskState,
  useObligations,
  useOperatorDecisions,
  useOverview,
  usePending,
  useStatusVector,
  useDecisionTrace,
} from "../lib/hooks";
import type {
  DecisionsDoc,
  ExecuteResult,
  OperatorDecision,
  PendingSlot,
  PreviewResult,
  QuoteProvenance,
  ReviewedAction,
} from "../lib/types";
import { age, num, pct, sgn, usd } from "../lib/format";
import { deskCalc, deskCodes, mandateHint, prettyModel } from "../lib/derive";
import { Spark } from "../lib/spark";
import MiniTile from "../fleet/MiniTile";
import ProposalRow from "./ProposalRow";
import FeasibilityDetails from "./FeasibilityDetails";
import {
  derive,
  executionDisposition,
  quoteProvenanceLabel,
  reviewReducer,
  type ReviewModel,
  type RowDecision,
} from "./state";
import { to, type AnalysisMode } from "../router";
import { play } from "../../lib/sounds";
import AnalysisFallbackNotice from "../observatory/AnalysisFallbackNotice";
import { string, traceStep } from "../observatory/fieldModel";

type DevState =
  | "closed"
  | "infeasible"
  | "decided"
  | "executed"
  | "alldrops"
  | "conflict"
  | "fallback"
  | null;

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

function rowsOf(slot: PendingSlot | undefined): ReviewedAction[] {
  if (!slot || slot.pending === false) return [];
  return [...(slot.approved ?? []), ...(slot.modified ?? [])];
}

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
  const devState: DevState = import.meta.env.DEV && urlState ? (urlState as DevState) : null;
  const phone = useIsPhone();
  const queryClient = useQueryClient();

  const { data: overview } = useOverview();
  const { data: vector } = useStatusVector();
  const { data: state } = useDeskState(pid);
  const { data: slot } = usePending(pid, mode);
  const fallbackSlot = (slot?.ai_mode ?? "").includes("fallback");
  const { data: fallbackTrace } = useDecisionTrace(pid, fallbackSlot ? slot?.trace_id ?? null : null);
  const fallbackReason = string(traceStep(fallbackTrace, "ai_allocator_fallback")?.reason) || string(traceStep(fallbackTrace, "ai_allocator_fallback")?.error);
  const { data: savedDecisions, isSuccess: decisionsLoaded } = useOperatorDecisions(pid, mode);
  const { data: obligations } = useObligations();

  const summary = overview?.portfolios?.find((p) => p.id === pid);
  const rows = useMemo(() => rowsOf(slot), [slot]);
  const sells = rows.filter((r) => r.original.action_type === "SELL");
  const buys = rows.filter((r) => r.original.action_type === "BUY");
  const vetoed = slot?.vetoed ?? [];
  const retryState = slot?.retry_state;

  const [model, dispatch] = useReducer(reviewReducer, { rows: {}, armed: false } as ReviewModel);
  const [expanded, setExpanded] = useState<Record<string, boolean>>({});
  const [busy, setBusy] = useState(false);
  const [result, setResult] = useState<{ status: number; body: ExecuteResult & { detail?: string } } | null>(null);
  const d = derive(rows, model);

  /* hydrate persisted decisions once per slot (market-closed persistence) */
  const hydratedFor = useRef<string | null>(null);
  useEffect(() => {
    const tid = slot?.trace_id ?? null;
    if (!tid || hydratedFor.current === tid) return;
    if (!decisionsLoaded) return;
    hydratedFor.current = tid;
    const rowsInit: Record<string, RowDecision> = {};
    if (savedDecisions?.trace_id === tid && savedDecisions.decisions) {
      for (const [pidKey, dec] of Object.entries(savedDecisions.decisions)) {
        rowsInit[pidKey] = {
          decision: dec.decision,
          reason_code: dec.reason_code,
          note: dec.note,
        };
      }
    }
    // Hydrating an empty map is intentional: decisions from a superseded
    // trace must never leak into a new review batch.
    dispatch({ type: "hydrate", rows: rowsInit });
    if (devState === "decided" || devState === "infeasible") {
      const all: Record<string, RowDecision> = {};
      rows.forEach((r) => (all[r.original.proposal_id] = { decision: "accept" }));
      if (devState === "infeasible") {
        const cut = sells[Math.min(3, Math.max(0, sells.length - 1))];
        if (cut) all[cut.original.proposal_id] = { decision: "reject", reason_code: "SIZE" };
      }
      dispatch({ type: "hydrate", rows: all });
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [slot?.trace_id, savedDecisions, decisionsLoaded, devState]);

  /* persist decisions (debounced) so market-closed reviews survive to commit */
  const persistTimer = useRef<number | null>(null);
  // A save still waiting on its debounce when the view unmounts (navigation,
  // or a phone crossing the 760px line) is sent, not dropped.
  const pendingPersist = useRef<(() => void) | null>(null);
  useEffect(
    () => () => {
      pendingPersist.current?.();
    },
    [],
  );
  useEffect(() => {
    // Only the latest decisions may be flushed on unmount; a superseded or
    // post-execution save is dropped.
    pendingPersist.current = null;
    if (
      !slot?.trace_id ||
      result ||
      !decisionsLoaded ||
      hydratedFor.current !== slot.trace_id
    )
      return;
    if (persistTimer.current) window.clearTimeout(persistTimer.current);
    const traceId = slot.trace_id;
    const persist = () => {
      pendingPersist.current = null;
      const payload: Record<string, OperatorDecision | null> = Object.fromEntries(rows.map((r) => {
        const id = r.original.proposal_id;
        const row = model.rows[id];
        return [
          id,
          row?.decision
            ? {
                decision: row.decision,
                reason_code: row.reason_code,
                note: row.note,
              }
            : null,
        ];
      }));
      // Write the cache before the request: a remount (a phone crossing the
      // 760px line) hydrates from it at once, and must not save an older set back.
      const decisionsKey = ["cr", "operator-decisions", pid, mode];
      const saved: Record<string, OperatorDecision> = {};
      Object.entries(payload).forEach(([id, dec]) => {
        if (dec) saved[id] = dec;
      });
      queryClient.setQueryData<DecisionsDoc>(decisionsKey, (old) => ({
        ...old,
        trace_id: traceId,
        decisions: saved,
      }));
      crApi
        .recordDecisions(pid, payload, mode)
        .then((doc) => queryClient.setQueryData(decisionsKey, doc))
        .catch((e) => {
          console.error("[trade-review] persisting decisions failed:", e);
        });
    };
    pendingPersist.current = persist;
    persistTimer.current = window.setTimeout(persist, 600);
    return () => {
      if (persistTimer.current) window.clearTimeout(persistTimer.current);
    };
  }, [model.rows, pid, rows, slot?.trace_id, result, decisionsLoaded, mode, queryClient]);

  /* engine-truth feasibility for the approved subset (debounced) */
  const [preview, setPreview] = useState<PreviewResult | null>(null);
  const [previewFor, setPreviewFor] = useState<string>("");
  const [previewError, setPreviewError] = useState<string | null>(null);
  const approvedKey = d.approvedIds.slice().sort().join(",");
  useEffect(() => {
    if (!slot?.trace_id) return;
    const key = approvedKey;
    // A changed approval subset invalidates any error from the previous preview.
    // eslint-disable-next-line react-hooks/set-state-in-effect
    setPreviewError(null);
    const t = window.setTimeout(() => {
      crApi
        .executePreview(pid, d.approvedIds, mode)
        .then((p) => {
          setPreview(p);
          setPreviewFor(key);
          setPreviewError(null);
        })
        .catch((e) => {
          console.error("[trade-review] preview failed:", e);
          setPreview(null);
          setPreviewFor(key);
          setPreviewError(e instanceof Error ? e.message : String(e));
        });
    }, 250);
    return () => window.clearTimeout(t);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [approvedKey, pid, slot?.trace_id, mode]);

  const previewFresh = previewFor === approvedKey && preview != null;
  const forceInfeasible = devState === "infeasible";
  const feasible = forceInfeasible
    ? false
    : previewFresh
      ? preview!.feasible
      : d.approvedIds.length === 0;

  const dependents = useMemo(() => {
    if (forceInfeasible && preview == null) {
      // dev fallback when preview endpoint unavailable: last buys are the dependents
      return buys.slice(-2).map((b) => b.original.ticker);
    }
    return previewFresh ? preview!.decisions
      .filter((decision) => decision.action_type === "BUY" && decision.outcome !== "ACCEPT")
      .map((decision) => decision.ticker) : [];
  }, [forceInfeasible, preview, previewFresh, buys]);

  const cutSells = useMemo(
    () =>
      !feasible
        ? sells
            .filter((s) => model.rows[s.original.proposal_id]?.decision === "reject")
            .map((s) => s.original.ticker)
        : [],
    [feasible, sells, model.rows],
  );

  const sessionStatus = overview?.session_status;
  const offSessionExecution = Boolean(sessionStatus && sessionStatus !== "regular_hours");
  const executionOpen =
    (overview?.execution_window?.allowed ?? sessionStatus === "regular_hours") &&
    devState !== "closed";
  const executionMessage =
    devState === "closed"
      ? "Execution is unavailable in this preview state."
      : (overview?.execution_window?.message ?? "Execution is unavailable right now.");
  const executionSessionLabel =
    sessionStatus === "pre_market"
      ? "pre-market"
      : sessionStatus === "after_hours"
        ? "after hours"
        : "market closed";
  const executionBlockedLabel = "Execution unavailable";
  const isFallbackBatch =
    devState === "fallback" || (slot?.ai_mode ?? "").toLowerCase().includes("fallback");

  const committed = result != null || devState === "executed" || devState === "alldrops";
  const isConflict = (result != null && result.status === 409) || devState === "conflict";
  const locked = busy || committed || isConflict;

  const proceeds = previewFresh ? preview!.proceeds : 0;
  const cost = previewFresh ? preview!.cost : 0;
  const cashAfter = previewFresh
    ? preview!.cash_now + preview!.proceeds - preview!.cost
    : (state?.cash ?? 0);

  const commit = useCallback(async () => {
    if (!model.armed || !feasible || !executionOpen || busy) return;
    if (devState) return; // dev states never execute
    play("commit");
    setBusy(true);
    try {
      const res = await crApi.execute(
        pid,
        d.approvedIds,
        d.rejectedComplete,
        mode,
        offSessionExecution,
      );
      setResult(res);
      if (res.status >= 400 || res.body.blocked || (d.approvedIds.length > 0 && res.body.executed === 0)) {
        play("error");
      } else {
        play("success");
      }
    } catch (e) {
      console.error("[trade-review] execute failed:", e);
      play("error");
      setResult({ status: 0, body: { executed: 0, detail: e instanceof Error ? e.message : String(e) } });
    } finally {
      setBusy(false);
    }
  }, [model.armed, feasible, executionOpen, busy, devState, pid, d.approvedIds, d.rejectedComplete, mode, offSessionExecution]);

  /* ---------- context panel ---------- */
  const calc = state ? deskCalc(state) : null;
  const noBatch = slot !== undefined && rows.length === 0;
  const batchTickers = new Set(rows.map((r) => r.original.ticker));
  const held = (state?.positions ?? [])
    .filter((p) => !batchTickers.has(p.ticker))
    .sort((a, b) => b.market_value - a.market_value)
    .slice(0, 8);
  const name = summary?.name ?? pid;
  const headline = isConflict
    ? `${name} — Executed via another surface`
    : committed
      ? `${name} — Cycle result`
      : noBatch
        ? `${name} — No trades pending`
        : `${name} — Awaiting your review`;
  const thesis = slot?.portfolio_thesis ?? null;
  const others = (overview?.portfolios ?? []).filter(
    (p) => p.id !== pid && p.status !== "retired" && p.status !== "paused",
  );
  const codes = deskCodes(
    (overview?.portfolios ?? []).filter((p) => p.status !== "retired" && p.status !== "paused").map((p) => p.id),
  );
  const statusById = new Map((vector?.desks ?? []).map((s) => [s.portfolio_id, s]));
  const pendingObligation = (obligations?.items ?? []).find(
    (o) => o.kind === "pending_batch" && o.portfolio_id === pid,
  );

  const displayDayPnl = summary?.day_pnl ?? calc?.dayPnl ?? 0;
  const displayDayPct =
    summary && summary.equity !== displayDayPnl
      ? (displayDayPnl / (summary.equity - displayDayPnl)) * 100
      : (calc?.dayPct ?? 0);

  return (
    <div className="frame">
      <main className="ctxcol" aria-label="Portfolio context">
        <div className="ctxpanel">
          <div className="thead">
            <span className="code" style={{ fontFamily: "var(--mono)", fontSize: 10, color: "var(--ink-3)" }}>
              {codes[pid] ?? ""}
            </span>
            <span className="tname" style={{ fontSize: 15, fontWeight: 600 }}>
              {headline}
            </span>
            <span style={{ fontSize: 11, color: "var(--ink-3)", fontStyle: "italic" }}>
              {state ? mandateHint(state.config) : ""} ·{" "}
              {prettyModel(state?.pm_model ?? (typeof state?.config?.ai_model === "string" ? (state.config.ai_model as string) : null))}
              {state ? ` · ${state.transactions?.length ?? 0} trades` : ""}
            </span>
            <span
              className={
                "led " +
                (committed || isConflict ? "ok" : noBatch ? "off" : "warn") +
                (committed || isConflict || noBatch ? "" : " pulse")
              }
              style={{ marginLeft: "auto" }}
              aria-hidden="true"
            ></span>
          </div>
          {calc ? (
            <div className="ctxgrid">
              <div>
                <div className="mono" style={{ fontSize: 26, fontWeight: 600 }}>
                  {usd(calc.equity)}
                </div>
                <div className={"mono " + sgn(displayDayPnl)} style={{ fontSize: 12.5 }}>
                  {usd(displayDayPnl, { sign: true })} · {pct(displayDayPct)} today
                </div>
              </div>
              <span className="readout">
                <span className="microlabel">Cash now</span>
                <span className="val">
                  {usd(calc.cash)} · {calc.equity ? ((calc.cash / calc.equity) * 100).toFixed(1) : "0.0"}%
                </span>
              </span>
              <span className="readout">
                <span className="microlabel">Positions</span>
                <span className="val">{state?.positions.length ?? 0} held</span>
              </span>
              <span className="readout">
                <span className="microlabel">All-time</span>
                <span className={"val " + sgn(calc.allTime)}>{pct(calc.allTime)}</span>
              </span>
              {slot?.trace_id ? (
                <span className="readout">
                  <span className="microlabel">Cycle</span>
                  <span className="val" style={{ fontSize: 10.5 }}>
                    …{slot.trace_id.slice(-13)}
                  </span>
                </span>
              ) : null}
            </div>
          ) : null}
          {calc && calc.eqs.length > 2 ? (
            <div className="eqspark">
              <Spark values={calc.eqs} w={780} h={34} />
            </div>
          ) : null}
          <div className="thesisline" style={{ marginTop: 9, maxWidth: "70ch" }}>
            {isFallbackBatch ? (
              <span style={{ color: "var(--amber)", fontStyle: "normal" }}>
                No thesis exists for this batch — it was produced by the deterministic fallback, not
                the PM.
              </span>
            ) : noBatch ? (
              <span style={{ color: "var(--ink-3)" }}>No analysis is awaiting review.</span>
            ) : thesis ? (
              <>
                “{thesis}”{" "}
                <span style={{ color: "var(--ink-3)", fontStyle: "normal" }}>— PM thesis, this cycle</span>
              </>
            ) : (
              <span style={{ color: "var(--ink-3)" }}>No thesis recorded for this cycle.</span>
            )}
          </div>
          {held.length ? (
            <div className="heldstrip">
              <span className="microlabel" style={{ width: "100%", marginBottom: 2 }}>
                Largest holdings staying put
              </span>
              {held.map((p) => (
                <span key={p.ticker} className="hc">
                  <b>{p.ticker}</b>{" "}
                  <span className={sgn(p.unrealized_pnl)}>{pct(p.unrealized_pnl_pct, { dp: 1 })}</span> ·{" "}
                  {usd(p.market_value, { compact: true })}
                </span>
              ))}
            </div>
          ) : null}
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
        </div>
        <div className="minigrid">
          {others.map((p) => (
            <MiniTile key={p.id} summary={p} status={statusById.get(p.id)} />
          ))}
        </div>
      </main>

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
            <p className="docknote" style={{ fontSize: 12 }}>
              {isFallbackBatch ? `No fallback trades are pending for ${name}. Analyze must be started manually if you choose to retry the PM call.` : `No proposed trades are pending for ${name}. Run Analyze to produce a batch — proposals land here undecided, and nothing trades until you commit.`}
            </p>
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
              {!executionOpen ? (
                <div className="statebanner calm">
                  <b>{executionBlockedLabel} — decide now, execute later</b>
                  Record decisions freely; they are saved with the batch. Arm Execution and Commit
                  Execution unlock when the execution window opens; prices revalidate at commit
                  either way.
                </div>
              ) : offSessionExecution ? (
                <div className="statebanner calm">
                  <b>{executionSessionLabel} execution available</b>
                  {sessionStatus === "closed"
                    ? " Fills use the latest bounded one-minute market observation and record its source, timestamp, session, and age."
                    : " Fills prefer a fresh uncached extended-hours quote, then use the bounded last-observed one-minute fallback. Older observations are explicitly labeled; daily closes and model prices stay forbidden."}
                </div>
              ) : null}
              <div className="reviewtools">
                {sells.length ? (
                  <span className="groupmicro" style={{ margin: 0 }}>
                    Sells first — they fund the buys
                  </span>
                ) : null}
                <div className="review-batch-actions">
                  <button
                    type="button"
                    className="acceptall"
                    aria-label={`Accept all ${d.total} proposed trades`}
                    disabled={locked || (d.allDecided && d.approvedIds.length === d.total)}
                    onClick={() => {
                      play("approve");
                      dispatch({
                        type: "acceptAll",
                        ids: rows.map((row) => row.original.proposal_id),
                      });
                    }}
                  >
                    {d.allDecided && d.approvedIds.length === d.total
                      ? "All accepted ✓"
                      : `Accept all ${d.total}`}
                  </button>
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
                </div>
              </div>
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
                            ? `Commit execution — ${d.approvedIds.length} · reject ${d.rejectedCount}`
                            : "Arm execution to enable commit"}
                  </button>
                </div>
                <p className="docknote">
                  {!executionOpen
                    ? `${executionMessage} Decisions are recorded with the batch and will be waiting.`
                    : offSessionExecution
                      ? "Commit revalidates under lock and writes the simulated ledger atomically. Closed-market fills use a timestamped observed market print, not a live quote."
                      : "Commit writes approvals and rejections to the record, revalidates under lock, fills at live prices, writes the simulated ledger atomically."}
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
          <b>Slot: retained · state RETRYABLE.</b> Decisions survive, the journal and evaluation
          cycle remain open, and no completed fill can replay.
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
        <b>⏸ Execution blocked — {body.market_status ?? "market closed"}</b>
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
  totalApproved: number;
  pid: string;
  mode: AnalysisMode;
  retryable?: boolean;
  retryableCount?: number;
}) {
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
      </p>
      {retryable ? (
        <>
          <p className="note">
            <b>Slot: retained · state RETRYABLE.</b> Operator decisions survived. Journal
            finalization and evaluation closure are deferred until the retained batch resolves.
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
            Journal finalization queued from the terminal result; evaluation events appended.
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
