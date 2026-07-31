/** OBSERVATORY — THE FORMATION OF A DECISION (spec §1 Observatory replacement).
 *  One continuous shot in eight chapters over real recorded state; live cycles
 *  bind to the analyze/progress channel (thinking stream + stage timestamps).
 *  Language stays honest: live pending batches say NOTHING HAS TRADED; an
 *  executed replay says nothing had traded at the decision frame. */

import { useEffect, useMemo, useRef, useState } from "react";
import {
  useAnalyzeProgress,
  useDecisionTrace,
  useDecisionsRecent,
  useDeskState,
  useFactorEfficacy,
  useJournal,
  useOverview,
  usePending,
  useWatchlist,
} from "../lib/hooks";
import { buildCast, type ObservatoryData, type ObsTicket } from "./cast";
import { ObservatoryEngine } from "./engine";
import { mss } from "../lib/format";
import { to, type AnalysisMode } from "../router";

const MODE_LABEL: Record<AnalysisMode, string> = {
  full: "FULL",
  buys_only: "BUYS ONLY",
  sells_only: "SELLS ONLY",
};

function TicketRow({ t, i, staggered }: { t: ObsTicket; i: number; staggered: boolean }) {
  const rej = t.act.startsWith("REJ");
  const act = rej ? "x" : t.act === "BUY" ? "b" : "s";
  return (
    <div
      className={"lrow" + (rej ? " rej" : "") + (staggered ? " reveal" : "")}
      style={staggered ? { animationDelay: `${i * 55}ms` } : undefined}
    >
      <span className={"act " + act}>{rej ? "✕ " + t.act.slice(4) : t.act}</span>
      <span className="tk">{t.tk}</span>
      <span className="mid">
        <span className="terms">
          {t.terms}
          {rej ? "" : " · " + t.n}
        </span>
        <span className="why" title={t.why}>
          {t.why}
        </span>
      </span>
    </div>
  );
}

export default function ObservatoryView({
  pid,
  phase,
  mode,
}: {
  pid: string;
  phase: string | null;
  mode: AnalysisMode;
}) {
  const { data: overview } = useOverview();
  const { data: state } = useDeskState(pid);
  const { data: slot, refetch: refetchPending } = usePending(pid, mode);
  const { data: watchlist } = useWatchlist(pid);
  const { data: efficacy } = useFactorEfficacy(pid);
  const { data: journal } = useJournal(pid);
  const { data: recent, isFetched: recentFetched } = useDecisionsRecent(pid);
  const [resolved, setResolved] = useState(false);
  const [handoffRunKey, setHandoffRunKey] = useState<string | null>(null);
  const liveRunKeyRef = useRef<string | null>(null);
  const requestedHandoffRef = useRef<string | null>(null);

  const summary = overview?.portfolios?.find((p) => p.id === pid);
  const name = (summary?.name ?? pid).toUpperCase();

  /* live cycle? poll the progress channel at theater cadence */
  const { data: prog } = useAnalyzeProgress(pid, true, mode);
  const isLive = prog?.status === "running";
  const progressRunKey = prog?.started_at ? `${pid}:${mode}:${prog.started_at}` : null;
  const progressDone =
    prog?.status === "complete" ||
    (prog?.stages ?? []).some((stage) => stage.name === "done");
  const donePayload = (prog?.stages ?? []).find((stage) => stage.name === "done")?.payload;
  const completedProposalCount =
    typeof donePayload?.proposed === "number"
      ? donePayload.proposed
      : Array.isArray(donePayload?.actions)
        ? donePayload.actions.length
        : null;
  const activeSlot = slot?.pending === false ? undefined : slot;
  const lastCycle = recent?.find((cycle) => (cycle.mode || "full") === mode);
  const traceId = !isLive ? (activeSlot?.trace_id ?? lastCycle?.trace_id ?? null) : null;
  const { data: trace, isFetched: traceFetched } = useDecisionTrace(pid, traceId);

  const containerRef = useRef<HTMLDivElement>(null);
  const engineRef = useRef<ObservatoryEngine | null>(null);

  const ready =
    state !== undefined &&
    slot !== undefined &&
    journal !== undefined &&
    (isLive ||
      (activeSlot
        ? !traceId || traceFetched
        : recentFetched && (!traceId || traceFetched)));

  const data: ObservatoryData | null = useMemo(() => {
    if (!ready || !state) return null;
    const stages = prog?.stages ?? [];
    const stagePayload = (n: string) => stages.find((s) => s.name === n)?.payload ?? {};
    const universeTotal =
      (stagePayload("scan_universe").universe as number) ??
      (stagePayload("scan_universe").total as number) ??
      null;
    const filteredTotal =
      (stagePayload("scan_prefiltered").survivors as number) ??
      (stagePayload("scan_scored").scored as number) ??
      null;
    return buildCast({
      pid,
      name,
      state,
      slot: activeSlot,
      watchlist: watchlist?.candidates ?? [],
      efficacy,
      journalContent: journal?.content ?? "",
      universeTotal: typeof universeTotal === "number" ? universeTotal : null,
      filteredTotal: typeof filteredTotal === "number" ? filteredTotal : null,
      prevCandidates: prog?.previous?.candidates ?? [],
      trace,
    });
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [ready, state, activeSlot, watchlist, efficacy, journal, trace, prog?.stages, pid, name]);

  const deliberationS = trace?.duration_ms
    ? trace.duration_ms / 1000
    : lastCycle?.duration_ms
      ? lastCycle.duration_ms / 1000
      : null;
  const typicalBand =
    prog?.typical_call_ms && prog.typical_call_ms.n > 0
      ? `${mss(prog.typical_call_ms.p25 / 1000)}–${mss(prog.typical_call_ms.p75 / 1000)}`
      : null;

  /* mount the engine once the cast is ready */
  useEffect(() => {
    if (!data || !containerRef.current) return;
    const root = document.querySelector<HTMLElement>(".cr-root");
    if (!root) return;
    let engine: ObservatoryEngine;
    try {
      engine = new ObservatoryEngine(containerRef.current, root, data, {
        fast: new URLSearchParams(window.location.search).get("fast") === "1",
        deliberationS,
        typicalBand,
        onResolve: () => setResolved(true),
      });
    } catch (e) {
      console.error("[observatory] engine init failed:", e);
      return;
    }
    engineRef.current = engine;
    engine.start(phase, isLive);
    return () => {
      engine.destroy();
      engineRef.current = null;
    };
    // The engine owns its own lifecycle; remount only on identity changes.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [data?.traceShort, pid, phase]);

  /* Live binding: keep the engine attached through the running → complete
     boundary. The final update is what releases the honest writing stall. */
  useEffect(() => {
    if (!engineRef.current || !prog) return;
    engineRef.current.liveThinking(prog.thinking ?? "", progressDone);
  }, [prog, progressDone]);

  /* A run completed in this mounted Observatory should never leave the
     operator guessing. Refresh the pending packet immediately instead of
     waiting for its normal poll, then make the destination explicit. */
  useEffect(() => {
    if (!progressRunKey) return;
    if (isLive) {
      liveRunKeyRef.current = progressRunKey;
      return;
    }
    if (
      liveRunKeyRef.current !== progressRunKey ||
      requestedHandoffRef.current === progressRunKey ||
      !progressDone
    ) return;
    requestedHandoffRef.current = progressRunKey;
    void refetchPending().finally(() => setHandoffRunKey(progressRunKey));
  }, [isLive, progressDone, progressRunKey, refetchPending]);

  const handoffVisible =
    progressRunKey != null && handoffRunKey === progressRunKey && progressDone && !isLive;

  useEffect(() => {
    if (!handoffVisible || !activeSlot?.pending) return;
    const reduced = window.matchMedia("(prefers-reduced-motion: reduce)").matches;
    const timer = window.setTimeout(() => {
      window.location.hash = to.review(pid, undefined, mode).slice(1);
    }, reduced ? 600 : 2200);
    return () => window.clearTimeout(timer);
  }, [handoffVisible, activeSlot?.pending, activeSlot?.trace_id, pid, mode]);

  const pendingCount = data ? data.tickets.filter((t) => !t.act.startsWith("REJ")).length : 0;
  const rejectedCount = data ? data.tickets.length - pendingCount : 0;

  return (
    <main className="obs-stage" aria-label="Observatory — the formation of a decision" ref={containerRef}>
      <canvas id="obs-canvas" aria-hidden="true"></canvas>

      {handoffVisible ? (
        <section className="obs-handoff" role="status" aria-live="assertive">
          <div className="obs-handoff-copy">
            <span className="obs-handoff-kicker">{name} ANALYSIS · COMPLETE</span>
            <h1>Decision formed.</h1>
            <p>
              {completedProposalCount != null
                ? `${completedProposalCount} proposed actions are ready for your review.`
                : "The proposed actions are ready for your review."}
              <strong> Nothing has traded.</strong>
            </p>
            {activeSlot?.pending ? (
              <>
                <span className="obs-handoff-status">OPENING TRADE REVIEW…</span>
                <a className="obs-handoff-action" href={to.review(pid, undefined, mode)}>
                  Review proposals now →
                </a>
              </>
            ) : (
              <span className="obs-handoff-status">FINALIZING THE REVIEW PACKET…</span>
            )}
          </div>
        </section>
      ) : null}

      <div className="obs-chapter">
        <div className="obs-kicker">
          Observatory — the formation of a decision · {name} · mode {MODE_LABEL[mode]} ·{" "}
          {isLive ? "LIVE" : "RECORDED"} · trace{" "}
          {data?.traceShort ?? "—"}
        </div>
        <div className="obs-chline">
          <span className="n" id="obs-ch-n">
            ·
          </span>
          <span className="t" id="obs-ch-title">
            {data ? "OPENING" : "ASSEMBLING THE RECORDED STATE…"}
          </span>
        </div>
        <div className="obs-sub" id="obs-ch-sub"></div>
        <div className="obs-elapsed" id="obs-elapsed"></div>
        <div className="obs-echo" id="obs-echo" aria-live="polite"></div>
      </div>

      <div className="obs-topright">
        <span className="obs-statuschip" id="obs-statuschip">
          {isLive ? "LIVE CYCLE · REAL STATE ONLY" : "RECORDED CYCLE REPLAY · REAL STATE ONLY"}
        </span>
        <button className="obs-btn" id="obs-skip">
          SKIP TO RESULT ▸ (S)
        </button>
      </div>

      <aside
        className="obs-write"
        id="obs-write"
        aria-label={isLive ? "The PM writing, live" : "The PM's recorded writing"}
      >
        <div className="obs-whead">
          <b id="obs-wtitle">
            {isLive ? "THE PM WRITES — LIVE STREAM" : "THE PM WRITES — ITS ACTUAL WORDS · RECORDED"}
          </b>
          <span className="obs-wmeta" id="obs-wmeta"></span>
        </div>
        <div className="obs-wbody" id="obs-wbody" tabIndex={0}>
          <div className="obs-streamtxt" id="obs-stream">
            <span style={{ color: "var(--ink-3)", fontStyle: "italic" }}>
              {data && !data.stream
                ? "No deliberation transcript was stored for this legacy cycle."
                : "— the stream begins when the PM starts writing —"}
            </span>
          </div>
        </div>
        <button className="obs-live" id="obs-live" hidden>
          ▼ RETURN TO LIVE
        </button>
        <div className="obs-wfoot">
          {data && !data.stream
            ? "This legacy trace preserves the validated decisions and per-trade rationale, but it does not contain a deliberation transcript."
            : `The full stream is kept — scroll up to reread anything; auto-follow pauses. Every word is what the PM actually wrote for this ${isLive ? "live" : "recorded"} cycle — nothing is generated for display.`}
        </div>
      </aside>

      <div className="obs-legend">
        <b>size</b> value · <b>ring</b> near-stop · <b>arc</b> forming buy · <b>gold</b> mentioned ·{" "}
        <b>dashed</b> funding · <b>dim</b> eliminated
      </div>

      <div className="obs-freeze" id="obs-freeze" hidden>
        <div className="obs-statement">
          <div className="l1">PROPOSED FUTURE STATE</div>
          <div className="l2">
            {data?.pendingReview ? "NOTHING HAS TRADED" : "AT THIS FRAME · NOTHING HAD TRADED YET"}
          </div>
        </div>
        <div className="obs-scrubrow">
          <span className="lbl">CURRENT</span>
          <input
            type="range"
            id="obs-scrub"
            min={0}
            max={100}
            defaultValue={100}
            aria-label="Scrub between current and proposed portfolio"
          />
          <span id="obs-scrub-label">PROPOSED</span>
        </div>
        <button className="obs-resolve" id="obs-resolve">
          Resolve into Trade Review →
        </button>
      </div>

      <aside className={"obs-ledger" + (resolved ? " show" : "")} id="obs-debrief" aria-label="Decision ledger">
        <div className="obs-lhead">
          <div className="l1">
            <b>DECISION LEDGER</b>
            <span className="dispo mixed">
              {data?.pendingReview ? "AWAITING YOUR REVIEW" : "RECORDED CYCLE"}
            </span>
            <span className="mono" style={{ fontSize: 10, color: "var(--ink-3)" }}>
              recorded cycle {data?.traceShort ?? "—"}
            </span>
          </div>
          {data?.thesis ? <div className="obs-lthesis">“{data.thesis}”</div> : null}
        </div>
        <div className="obs-lbody" id="tickets">
          {resolved && data
            ? data.tickets.map((t, i) => <TicketRow key={t.tk + t.act + i} t={t} i={i} staggered />)
            : null}
          {resolved && data && data.tickets.length === 0 ? (
            <p style={{ color: "var(--ink-3)", fontSize: 12, padding: "12px 0" }}>
              No batch is pending for this portfolio — this replay shows the book and board as
              recorded. Run Analyze to form a new decision.
            </p>
          ) : null}
        </div>
        <div className="obs-lfoot">
          <div className="stats">
            {data?.pendingReview ? (
              <>
                <b style={{ color: "var(--amber)" }}>Nothing has traded.</b> Every line lands
                undecided in the dock · validator: {pendingCount} accepted, {rejectedCount} rejected
              </>
            ) : (
              <>
                {data?.recordedExecuted
                  ? "This recorded cycle has already been resolved — its fills are on the ledger."
                  : "This recorded cycle is no longer pending — its decision trace remains on record."}
              </>
            )}
          </div>
          {data?.pendingReview ? (
            <a className="gobtn" href={to.review(pid, undefined, mode)}>
              Review {pendingCount} trades →
            </a>
          ) : (
            <a className="gobtn" href={to.desk(pid)}>
              View the book →
            </a>
          )}
        </div>
      </aside>
      <button className="obs-btn" id="obs-next" hidden>
        NEXT CHAPTER ▸
      </button>
    </main>
  );
}
