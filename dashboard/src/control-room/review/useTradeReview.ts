/** The Trade Review protocol itself: decisions, autosave, feasibility preview, arm and commit.
 *  One copy of this logic, used by Classic and by the new view, so both behave the same. */

import { useQueryClient } from "@tanstack/react-query";
import { useCallback, useEffect, useMemo, useReducer, useRef, useState } from "react";
import { crApi } from "../lib/api";
import { useDeskState, useOperatorDecisions, useOverview, usePending, useDecisionTrace } from "../lib/hooks";
import type { DecisionsDoc, ExecuteResult, OperatorDecision, PendingSlot, PreviewResult, ReviewedAction } from "../lib/types";
import { derive, reviewReducer, type ReviewModel, type RowDecision } from "./state";
import type { AnalysisMode } from "../router";
import { play } from "../../lib/sounds";
import { string, traceStep } from "../observatory/fieldModel";

export type DevState = "closed" | "infeasible" | "decided" | "executed" | "alldrops" | "conflict" | "fallback" | null;

export function rowsOf(slot: PendingSlot | undefined): ReviewedAction[] {
  if (!slot || slot.pending === false) return [];
  return [...(slot.approved ?? []), ...(slot.modified ?? [])];
}

export function useTradeReview(pid: string, urlState: string | null, mode: AnalysisMode) {
  const devState: DevState = import.meta.env.DEV && urlState ? (urlState as DevState) : null;
  const queryClient = useQueryClient();

  const { data: overview } = useOverview();
  const { data: state } = useDeskState(pid);
  const { data: slot } = usePending(pid, mode);
  const fallbackSlot = (slot?.ai_mode ?? "").includes("fallback");
  const { data: fallbackTrace } = useDecisionTrace(pid, fallbackSlot ? slot?.trace_id ?? null : null);
  const fallbackReason = string(traceStep(fallbackTrace, "ai_allocator_fallback")?.reason) || string(traceStep(fallbackTrace, "ai_allocator_fallback")?.error);
  const { data: savedDecisions, isSuccess: decisionsLoaded } = useOperatorDecisions(pid, mode);

  const rows = useMemo(() => rowsOf(slot), [slot]);
  const sells = rows.filter((r) => r.original.action_type === "SELL");
  const buys = rows.filter((r) => r.original.action_type === "BUY");
  const vetoed = slot?.vetoed ?? [];
  const retryState = slot?.retry_state;

  const [model, dispatch] = useReducer(reviewReducer, { rows: {}, armed: false } as ReviewModel);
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
        d.passedIds,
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
  }, [model.armed, feasible, executionOpen, busy, devState, pid, d.approvedIds, d.rejectedComplete, d.passedIds, mode, offSessionExecution]);

  /* Discard Run: the caller confirms first. Nothing executes; the batch is
     archived server-side and the pending view empties on the next refetch. */
  const [discardError, setDiscardError] = useState<string | null>(null);
  const [discarded, setDiscarded] = useState(false);
  const discardRun = useCallback(async (): Promise<boolean> => {
    const traceId = slot?.trace_id;
    if (!traceId || busy || committed || devState) return false;
    setBusy(true);
    setDiscardError(null);
    try {
      await crApi.discardRun(pid, traceId, mode);
      setDiscarded(true);
      play("controlClick");
      await Promise.all([
        queryClient.invalidateQueries({ queryKey: ["cr", "pending", pid, mode] }),
        queryClient.invalidateQueries({ queryKey: ["cr", "operator-decisions", pid, mode] }),
        queryClient.invalidateQueries({ queryKey: ["cr", "overview"] }),
        queryClient.invalidateQueries({ queryKey: ["cr", "obligations"] }),
      ]);
      return true;
    } catch (e) {
      console.error("[trade-review] discard failed:", e);
      play("error");
      setDiscardError(e instanceof Error ? e.message : String(e));
      return false;
    } finally {
      setBusy(false);
    }
  }, [slot?.trace_id, busy, committed, devState, pid, mode, queryClient]);

  return {
    devState, overview, state, slot, rows, sells, buys, vetoed, retryState, model, dispatch, busy, result, d,
    preview, previewFresh, previewError, feasible, dependents, cutSells, fallbackReason,
    sessionStatus, offSessionExecution, executionOpen, executionMessage, executionSessionLabel, executionBlockedLabel,
    isFallbackBatch, committed, isConflict, locked, proceeds, cost, cashAfter, commit,
    discardRun, discardError, discarded,
  };
}
