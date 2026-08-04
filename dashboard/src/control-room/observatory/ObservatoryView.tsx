/** OBSERVATORY — a visual projection of the real Analyze progress document.
 *  Live stage names, candidates, PM writing, completion, and results all come
 *  from the new backend run. Animation may lag or fast-forward; truth may not. */

import { useEffect, useMemo, useRef, useState } from "react";
import {
  useAnalyzeProgress,
  useDecisionTrace,
  useDecisionsRecent,
  useDeskState,
  useJournal,
  useOverview,
  usePending,
} from "../lib/hooks";
import { buildCast, type ObservatoryData, type ObsTicket } from "./cast";
import { ObservatoryEngine } from "./engine";
import { pendingPacketMatches, progressBelongsToLaunch } from "./runState";
import { progressStageVisual, runCandidates } from "./progressStage";
import { mss } from "../lib/format";
import { to, type AnalysisMode } from "../router";
import { play, type SoundCue } from "../../lib/sounds";

const MODE_LABEL: Record<AnalysisMode, string> = {
  full: "FULL",
  buys_only: "BUYS ONLY",
  sells_only: "SELLS ONLY",
};

const LIVE_STAGE_SOUND: Record<string, SoundCue> = {
  books_loaded: "book",
  scan_started: "market",
  scan_universe: "market",
  scan_prefiltered: "filters",
  scan_scored: "factors",
  scored: "factors",
  stops_checked: "gravity",
  pm_reading: "pmBegin",
  done: "analyzeComplete",
  failed: "analyzeError",
  scan_failed: "analyzeError",
};

const RECORDED_CHAPTER_SOUND: Record<string, SoundCue> = {
  book: "book",
  market: "market",
  filters: "filters",
  factors: "factors",
  gravity: "gravity",
  writing: "pmBegin",
  decision: "decisionLock",
  freeze: "analyzeComplete",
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
  launchMs,
}: {
  pid: string;
  phase: string | null;
  mode: AnalysisMode;
  launchMs: number | null;
}) {
  const { data: overview } = useOverview();
  const { data: state } = useDeskState(pid);
  const { data: slot, refetch: refetchPending } = usePending(pid, mode);
  const { data: journal } = useJournal(pid);
  const { data: recent, isFetched: recentFetched } = useDecisionsRecent(pid);
  const [resolved, setResolved] = useState(false);
  const [handoffRunKey, setHandoffRunKey] = useState<string | null>(null);
  const requestedHandoffRef = useRef<string | null>(null);
  const soundLiveRunRef = useRef<string | null>(null);
  const soundedRunRef = useRef<string | null>(null);
  const soundedStagesRef = useRef(new Set<string>());
  const soundedStageCuesRef = useRef(new Set<SoundCue>());
  const thinkingLengthRef = useRef(0);

  const summary = overview?.portfolios?.find((p) => p.id === pid);
  const name = summary?.name ?? pid;

  /* live cycle? poll the progress channel at theater cadence */
  const launchRequested = phase === "launching" && launchMs != null;
  const { data: prog } = useAnalyzeProgress(pid, true, mode, launchRequested);
  const progressIsCurrent = progressBelongsToLaunch(prog?.started_at, launchMs);
  const isLive = progressIsCurrent && prog?.status === "running";
  const progressRunKey = prog?.started_at ? `${pid}:${mode}:${prog.started_at}` : null;
  const progressDone = progressIsCurrent && prog?.status === "complete";
  const runStages = progressIsCurrent ? (prog?.stages ?? []) : [];
  const liveStageVisuals = runStages.map(progressStageVisual).filter((stage) => stage != null);
  const latestLiveVisual = liveStageVisuals.at(-1) ?? null;
  const pmStarted = runStages.some((stage) => stage.name === "pm_reading");
  const runBoard = isLive ? runCandidates(runStages) : [];
  const runBoardKey = runBoard.map((candidate) => `${candidate.ticker}:${candidate.score}`).join("|");
  const liveThinking = isLive ? (prog?.thinking ?? "") : "";
  const donePayload = (prog?.stages ?? []).find((stage) => stage.name === "done")?.payload;
  const completedTraceId =
    typeof donePayload?.trace_id === "string" ? donePayload.trace_id : null;
  const completedProposalCount =
    typeof donePayload?.proposed === "number"
      ? donePayload.proposed
      : Array.isArray(donePayload?.actions)
        ? donePayload.actions.length
        : null;
  const activeSlot = slot?.pending === false ? undefined : slot;
  const runMustBeFresh = launchRequested || phase === "running" || isLive;
  const packetIsCurrent = pendingPacketMatches(activeSlot, completedTraceId, runMustBeFresh);
  const progressFailed = progressIsCurrent && prog?.status === "failed";
  const waitingForFreshRun = launchRequested && !progressIsCurrent;
  const waitingForPacket =
    runMustBeFresh &&
    progressDone &&
    (!packetIsCurrent || handoffRunKey !== progressRunKey);
  const launchGateVisible = waitingForFreshRun || waitingForPacket || progressFailed;
  const lastCycle = recent?.find((cycle) => (cycle.mode || "full") === mode);
  const castSlot = isLive || launchGateVisible ? undefined : activeSlot;
  const traceId =
    !isLive && !launchGateVisible
      ? (packetIsCurrent ? activeSlot?.trace_id : lastCycle?.trace_id) ?? null
      : null;
  const { data: trace, isFetched: traceFetched } = useDecisionTrace(pid, traceId);

  const containerRef = useRef<HTMLDivElement>(null);
  const engineRef = useRef<ObservatoryEngine | null>(null);

  const ready =
    !launchGateVisible &&
    state !== undefined &&
    slot !== undefined &&
    journal !== undefined &&
    (isLive ||
      (castSlot
        ? !traceId || traceFetched
        : recentFetched && (!traceId || traceFetched)));

  const data: ObservatoryData | null = useMemo(() => {
    if (!ready || !state) return null;
    const cast = buildCast({
      pid,
      name,
      state,
      slot: castSlot,
      watchlist: runBoard,
      efficacy: undefined,
      journalContent: journal?.content ?? "",
      universeTotal: null,
      filteredTotal: null,
      prevCandidates: [],
      trace,
    });
    return isLive
      ? {
          ...cast,
          stream: liveThinking,
          sells: [],
          buys: [],
          rejected: [],
          lenses: [],
          ghosts: [],
          tickets: [],
          thesis: null,
          pendingReview: false,
          factorIC: {},
        }
      : cast;
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [ready, state, castSlot, journal, trace, pid, name, isLive, liveThinking, runBoardKey]);

  const deliberationS = trace?.duration_ms
    ? trace.duration_ms / 1000
    : lastCycle?.duration_ms
      ? lastCycle.duration_ms / 1000
      : null;
  const typicalBand =
    prog?.typical_call_ms && prog.typical_call_ms.n > 0
      ? `${mss(prog.typical_call_ms.p25 / 1000)}–${mss(prog.typical_call_ms.p75 / 1000)}`
      : null;
  const handoffVisible =
    progressRunKey != null &&
    handoffRunKey === progressRunKey &&
    progressDone &&
    !isLive &&
    packetIsCurrent;

  /* Sound follows backend truth, not the animation clock. If several stages
     land in one 500ms poll, sound only the newest one instead of stacking a
     burst of stale cues. The same completed document is silent on later visits. */
  useEffect(() => {
    if (!prog || !progressRunKey || !progressIsCurrent) return;
    if (isLive || launchRequested) soundLiveRunRef.current = progressRunKey;
    if (!isLive && soundLiveRunRef.current !== progressRunKey) return;

    if (soundedRunRef.current !== progressRunKey) {
      soundedRunRef.current = progressRunKey;
      soundedStagesRef.current = new Set();
      soundedStageCuesRef.current = new Set();
      thinkingLengthRef.current = 0;
    }

    let newestCue: SoundCue | null = null;
    for (const stage of prog.stages ?? []) {
      if (soundedStagesRef.current.has(stage.name)) continue;
      soundedStagesRef.current.add(stage.name);
      const cue = LIVE_STAGE_SOUND[stage.name];
      if (cue && !soundedStageCuesRef.current.has(cue)) {
        soundedStageCuesRef.current.add(cue);
        newestCue = cue;
      }
    }
    if (newestCue) play(newestCue);
  }, [prog, progressRunKey, isLive, progressIsCurrent, launchRequested]);

  /* The PM stream is polled in chunks. A sparse tape texture acknowledges
     meaningful arrivals; it never clicks for every character. A known ticker
     earns the occasional brighter locator ping. */
  useEffect(() => {
    if (!isLive || !progressRunKey) return;
    const thinking = liveThinking;
    if (thinking.length < thinkingLengthRef.current) thinkingLengthRef.current = 0;
    const fresh = thinking.slice(thinkingLengthRef.current);
    thinkingLengthRef.current = thinking.length;
    if (fresh.length < 64) return;

    const known = new Set<string>([
      ...(data?.holdings.map((holding) => holding.t) ?? []),
      ...(data?.watch.map((candidate) => candidate.t) ?? []),
      ...(data?.sells.map((decision) => decision.t) ?? []),
      ...(data?.buys.map((decision) => decision.t) ?? []),
    ]);
    const namedTicker = fresh.match(/\b[A-Z][A-Z0-9.]{1,5}\b/g)?.some((word) => known.has(word));
    play(namedTicker ? "ticker" : "pmBurst");
  }, [liveThinking, isLive, progressRunKey, data]);

  /* mount the engine once the cast is ready */
  useEffect(() => {
    if (!data || !containerRef.current || launchGateVisible || handoffVisible) return;
    const root = document.querySelector<HTMLElement>(".cr-root");
    if (!root) return;
    let engine: ObservatoryEngine;
    try {
      const liveAtMount = isLive;
      engine = new ObservatoryEngine(containerRef.current, root, data, {
        fast: new URLSearchParams(window.location.search).get("fast") === "1",
        deliberationS,
        typicalBand,
        onResolve: () => setResolved(true),
        onChapter: (id) => {
          if (!liveAtMount) {
            const cue = RECORDED_CHAPTER_SOUND[id];
            if (cue) play(cue);
          }
        },
        onDecision: (kind) => play(kind === "sell" ? "sellDecision" : "buyDecision"),
      });
    } catch (e) {
      console.error("[observatory] engine init failed:", e);
      return;
    }
    engineRef.current = engine;
    engine.start(isLive ? phase : "debrief", isLive);
    return () => {
      engine.destroy();
      engineRef.current = null;
    };
    // The engine owns its own lifecycle; remount only on identity changes.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [data?.traceShort, pid, phase, isLive, runBoardKey, launchGateVisible, handoffVisible]);

  /* Live binding: keep the engine attached through the running → complete
     boundary. The final update is what releases the honest writing stall. */
  useEffect(() => {
    if (!engineRef.current || !prog || !progressIsCurrent || !isLive) return;
    engineRef.current.syncLiveProgress(
      latestLiveVisual,
      liveThinking,
      progressDone,
      pmStarted,
    );
  }, [prog, progressDone, progressIsCurrent, isLive, latestLiveVisual, liveThinking, pmStarted]);

  /* A run completed in this mounted Observatory should never leave the
     operator guessing. Refresh the pending packet immediately instead of
     waiting for its normal poll, then make the destination explicit. */
  useEffect(() => {
    if (!progressRunKey || !progressIsCurrent || !runMustBeFresh || isLive) return;
    if (
      requestedHandoffRef.current === progressRunKey ||
      !progressDone
    ) return;
    requestedHandoffRef.current = progressRunKey;
    void refetchPending()
      .then(() => setHandoffRunKey(progressRunKey))
      .catch(() => {
        requestedHandoffRef.current = null;
      });
  }, [
    isLive,
    progressDone,
    progressRunKey,
    progressIsCurrent,
    runMustBeFresh,
    refetchPending,
  ]);

  useEffect(() => {
    if (!handoffVisible || !activeSlot) return;
    const reduced = window.matchMedia("(prefers-reduced-motion: reduce)").matches;
    const timer = window.setTimeout(() => {
      window.location.hash = to.review(pid, undefined, mode).slice(1);
    }, reduced ? 600 : 2200);
    return () => window.clearTimeout(timer);
  }, [handoffVisible, activeSlot, pid, mode]);

  const pendingCount = data ? data.tickets.filter((t) => !t.act.startsWith("REJ")).length : 0;
  const rejectedCount = data ? data.tickets.length - pendingCount : 0;

  if (launchGateVisible) {
    const failedStage = [...(prog?.stages ?? [])]
      .reverse()
      .find((stage) => stage.name === "failed");
    const failure =
      typeof failedStage?.payload?.error === "string"
        ? failedStage.payload.error
        : "The analyze service did not complete this run.";
    return (
      <main className="obs-stage obs-launch-gate" aria-label={`${name} Analyze status`}>
        <section role="status" aria-live="assertive">
          <span className={progressFailed ? "fault" : "live"}>
            {progressFailed
              ? `${name} ANALYZE · STOPPED`
              : waitingForPacket
                ? `${name} ANALYZE · COMPLETE`
                : `${name} ANALYZE · STARTING`}
          </span>
          <h1>
            {progressFailed
              ? "The run stopped."
              : waitingForPacket
                ? "Sealing the review packet."
                : "Starting analysis…"}
          </h1>
          <p>
            {progressFailed
              ? failure
              : waitingForPacket
                ? "The PM has finished. Trade Review will open only after this run’s decision packet is verified."
                : "Waiting for the new backend run to report its first progress event. The previous cycle will not be replayed."}
          </p>
          {progressFailed ? (
            <a href={to.commands(pid)}>Return to portfolio commands →</a>
          ) : (
            <i aria-hidden="true"><b></b><b></b><b></b></i>
          )}
        </section>
      </main>
    );
  }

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
            {activeSlot ? (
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
            {isLive ? (latestLiveVisual?.title ?? "ANALYSIS STARTED") : "RECORDED RESULT"}
          </span>
        </div>
        <div className="obs-sub" id="obs-ch-sub">
          {isLive
            ? (latestLiveVisual?.detail ?? "Waiting for the first backend progress event.")
            : "This run is complete; only its recorded result is displayed."}
        </div>
        <div className="obs-elapsed" id="obs-elapsed"></div>
        <div className="obs-echo" id="obs-echo" aria-live="polite"></div>
        {isLive && liveStageVisuals.length ? (
          <ol className="obs-real-stage-feed" aria-label="Backend Analyze events">
            {liveStageVisuals.slice(-6).map((stage, index) => (
              <li key={`${stage.id}-${index}`} className={index === liveStageVisuals.slice(-6).length - 1 ? "current" : ""}>
                <span>{String(runStages.length - liveStageVisuals.slice(-6).length + index + 1).padStart(2, "0")}</span>
                {stage.title}
              </li>
            ))}
          </ol>
        ) : null}
      </div>

      <div className="obs-topright">
        <span className="obs-statuschip" id="obs-statuschip">
          {isLive ? "LIVE CYCLE · REAL STATE ONLY" : "RECORDED CYCLE REPLAY · REAL STATE ONLY"}
        </span>
        <button className="obs-btn" id="obs-skip">
          SKIP ANIMATION ▸ (S)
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
        {isLive ? (
          <><b>node</b> real holding or this-run candidate · <b>ring</b> near-stop · <b>line</b> named by the PM</>
        ) : (
          <><b>size</b> value · <b>ring</b> near-stop · <b>violet</b> recorded proposal</>
        )}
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
