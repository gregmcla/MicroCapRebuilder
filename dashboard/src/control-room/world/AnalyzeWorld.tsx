// Analyze in the world: the PM works around the real run. Every stage, count and word comes from the run's
// own progress document or trace (useAnalyzeRun); nothing is invented. A recorded run can be watched again.
import { useEffect, useMemo, useRef, useState, type MutableRefObject, type RefObject } from "react";
import { play, type SoundCue } from "../../lib/sounds";
import { useWatchlist } from "../lib/hooks";
import { candidatesAt, fieldEvents, fieldProposals, mentionedTickers, pmDecision, stageNumber, string, traceStep, type FieldEvent, type FieldPhase } from "../observatory/fieldModel";
import { useAnalyzeRun } from "../observatory/useAnalyzeRun";
import { to, type AnalysisMode } from "../router";
import type { ScenePick, WorldScene } from "./engine/scene";
import type { ReviewCallbacks } from "./ReviewWorld";
import { dateTime, signedPct, titleWords } from "./sections/text";

const CUES: Record<FieldPhase, SoundCue> = { book: "book", discovery: "market", pm: "pmBegin", validation: "decisionLock", review: "analyzeComplete" };
const STEPS: [FieldPhase, string][] = [
  ["book", "The Book"],
  ["discovery", "The Market"],
  ["pm", "The PM"],
  ["validation", "Validator"],
  ["review", "Plan Ready"],
];
const MODE_NAME: Record<AnalysisMode, string> = { full: "Full", buys_only: "Buys Only", sells_only: "Sells Only" };
const n = (v: number | null | undefined) => (v == null ? "" : v.toLocaleString("en-US"));

/** The line under the stage. Counts come straight from the event. */
function eventLine(e: FieldEvent | undefined): { title: string; detail: string } {
  if (!e) return { title: "Starting Analyze", detail: "" };
  const p = e.payload;
  const num = (k: string) => (typeof p[k] === "number" ? (p[k] as number) : null);
  const name = e.id.split(":")[0];
  switch (name) {
    case "watchlist_fresh":
      return { title: "The Watchlist Is Fresh", detail: num("age_hours") == null ? "" : `Scanned ${num("age_hours")!.toFixed(1)} hours ago.` };
    case "scan_started":
      return { title: "Scanning The Market", detail: string(p.reason) };
    case "scan_universe":
      return { title: `${n(num("tickers"))} Stocks In The Universe`, detail: "" };
    case "scan_bars_ready":
      return { title: "Price History Loaded", detail: num("covered") == null ? "" : `${n(num("covered"))} of ${n(num("universe"))} have real price history.` };
    case "scan_prefiltered":
      return { title: `${n(num("survivors"))} Of ${n(num("universe"))} Pass Price And Volume`, detail: "" };
    case "scan_scored":
      return { title: `${n(num("scored"))} Scored`, detail: num("candidates") == null ? "" : `${n(num("candidates"))} candidates.` };
    case "scan_failed":
      return { title: "The Scan Failed, Using The Existing Watchlist", detail: string(p.error) };
    case "watchlist_refreshed":
      return { title: "Watchlist Refreshed", detail: `${n(num("discovered"))} found${num("active") == null ? "" : `, ${n(num("active"))} active`}.` };
    case "books_loaded":
      return { title: `${n(num("positions"))} Holdings Read`, detail: num("equity") == null ? "" : `$${Math.round(num("equity")!).toLocaleString("en-US")} equity.` };
    case "stops_checked":
      return { title: num("flagged") ? `${n(num("flagged"))} Holdings Flagged` : "Stops And Targets Checked", detail: "" };
    case "scored":
      return { title: `${n(num("candidates"))} Candidates Go To The PM`, detail: "" };
    case "pm_reading":
      return { title: "The PM Is Deciding", detail: "" };
    case "pm_decided":
      return { title: "The PM Answered", detail: "The validator is checking the plan." };
    case "plan_ready":
    case "done":
      return { title: "Plan Ready", detail: "" };
    case "failed":
      return { title: "Analysis Failed", detail: string(p.error) || e.detail };
    default:
      return { title: titleWords(e.title), detail: e.phase === "book" || /error/i.test(e.detail) ? "" : "" };
  }
}

export default function AnalyzeWorld({
  pid,
  name,
  phase,
  mode,
  launchMs,
  sceneRef,
  callbacksRef,
  onClose,
}: {
  pid: string;
  name: string;
  phase: string | null;
  mode: AnalysisMode;
  launchMs: number | null;
  sceneRef: RefObject<WorldScene | null>;
  callbacksRef: MutableRefObject<ReviewCallbacks | null>;
  onClose(): void;
}) {
  const run = useAnalyzeRun(pid, phase, mode, launchMs);
  const { data: watch } = useWatchlist(pid);
  const events = useMemo(() => fieldEvents(run.progress, run.trace), [run.progress, run.trace]);
  const live = run.running || run.waiting;
  // null means the frontier: the newest event, which is where a live run always stays.
  const [cursor, setCursor] = useState<number | null>(null);
  const [paused, setPaused] = useState(false);
  const [secs, setSecs] = useState(false);
  const [focus, setFocus] = useState<string | null>(null);
  const at = cursor == null || live ? events.length - 1 : Math.min(cursor, events.length - 1);
  const atFrontier = at === events.length - 1;
  const observed = useMemo(() => events.slice(0, at + 1), [events, at]);
  const current = observed[observed.length - 1];
  const stagePhase: FieldPhase = run.failed ? current?.phase ?? "book" : current?.phase ?? "book";

  // A recorded run plays forward at a readable pace.
  useEffect(() => {
    if (cursor == null || live || paused) return;
    if (cursor >= events.length - 1) return;
    const t = window.setTimeout(() => setCursor(cursor + 1), 1500);
    return () => window.clearTimeout(t);
  }, [cursor, live, paused, events.length]);

  const allCandidates = useMemo(() => candidatesAt(events), [events]);
  const candidates = useMemo(() => candidatesAt(observed), [observed]);
  const hasMoves = allCandidates.some((c) => c.move != null);
  const proposals = useMemo(() => fieldProposals(run.trace, run.packet), [run.trace, run.packet]);
  const decision = useMemo(() => pmDecision(run.trace, run.packet, events), [run.trace, run.packet, events]);
  const thinking = (run.progress?.thinking ?? "").trim();
  const sectors = useMemo(() => {
    const m = new Map<string, string>();
    allCandidates.forEach((c) => m.set(c.ticker, c.sector));
    (watch?.candidates ?? []).forEach((c) => {
      if (!m.get(c.ticker)) m.set(c.ticker, c.sector ?? "");
    });
    return m;
  }, [allCandidates, watch?.candidates]);

  const reviewable = run.packet ? (run.packet.approved?.length ?? 0) + (run.packet.modified?.length ?? 0) : 0;
  const finished = !live && !run.failed && !run.sealing && atFrontier;

  // ---------- What the world shows
  const picks = useMemo<ScenePick[] | null>(() => {
    if (stagePhase === "book") return null;
    if ((stagePhase === "validation" || stagePhase === "review") && proposals.length) {
      return proposals.map((p) => ({
        ticker: p.ticker,
        sector: sectors.get(p.ticker) ?? "",
        side: p.status === "rejected" ? "stopped" : p.action === "SELL" ? "sell" : "buy",
        value: (p.shares ?? 0) * (p.price ?? 0),
        state: "none",
      }));
    }
    if (!candidates.length) return null;
    return candidates.slice(0, 24).map((c) => ({ ticker: c.ticker, sector: c.sector, side: "cand", value: c.score ?? 0, move: c.move, state: "none" }));
  }, [stagePhase, proposals, candidates, sectors]);
  const picksKey = picks ? picks.map((p) => `${p.ticker}:${p.side}:${p.move ?? ""}`).join(",") : "";
  useEffect(() => {
    sceneRef.current?.setPicks(picks, secs ? undefined : 0.16);
    // eslint-disable-next-line react-hooks/exhaustive-deps -- the key stands for the list
  }, [picksKey, secs, sceneRef]);
  useEffect(() => {
    sceneRef.current?.setScanning(stagePhase === "discovery" && (!picks || live));
  }, [stagePhase, picks, live, sceneRef]);
  useEffect(() => {
    const scene = sceneRef;
    return () => {
      scene.current?.setPicks(null);
      scene.current?.setScanning(false);
      scene.current?.hoverPick(null);
    };
  }, [sceneRef]);

  // The book phase sweeps the holdings once.
  useEffect(() => {
    if (stagePhase === "book" && (live || cursor != null)) sceneRef.current?.quick("update");
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [stagePhase]);

  // The PM reaches for what it's reading: names in its own words when it has any, otherwise each candidate in turn.
  const mentioned = useMemo(() => (thinking ? mentionedTickers(thinking, allCandidates.map((c) => c.ticker)) : []), [thinking, allCandidates]);
  useEffect(() => {
    if (stagePhase !== "pm" || !picks?.length) {
      sceneRef.current?.hoverPick(null);
      return;
    }
    const pool = (mentioned.length ? mentioned : picks.map((p) => p.ticker)).filter((t) => picks.some((p) => p.ticker === t));
    if (!pool.length) return;
    let i = 0;
    const t = window.setInterval(() => {
      i = (i + 1) % pool.length;
      sceneRef.current?.hoverPick(pool[i]);
    }, 1100);
    return () => window.clearInterval(t);
  }, [stagePhase, picks, mentioned, sceneRef]);

  useEffect(() => {
    callbacksRef.current = {
      onPick: (t) => {
        setFocus(t);
        setSecs(true);
      },
      onHover: () => undefined,
    };
    return () => {
      callbacksRef.current = null;
    };
  }, [callbacksRef]);

  // Short notes on real events only.
  const lastCue = useRef<string | null>(null);
  const wasLive = useRef(false);
  const playing = cursor != null && !live;
  useEffect(() => {
    if (live) wasLive.current = true;
    if (!wasLive.current && !playing) return;
    const key = run.failed ? "failed" : stagePhase;
    if (lastCue.current === key) return;
    lastCue.current = key;
    if (run.failed) play("analyzeError");
    else play(CUES[stagePhase]);
  }, [stagePhase, run.failed, playing, live]);

  const line = eventLine(current);
  const counter = run.progress?.counters ? Object.values(run.progress.counters).find((c) => c.total && c.current < c.total) : undefined;
  const stats: [number | null, string][] = [
    [stageNumber(observed, "universe") ?? stageNumber(observed, "tickers"), "Universe"],
    [stageNumber(observed, "survivors"), "Passed Filters"],
    [stageNumber(observed, "scored"), "Scored"],
    [stageNumber(observed, "candidates"), "Candidates"],
  ];
  const say = stagePhase === "pm" && thinking ? thinking.slice(-280).replace(/^[^.!?]*[.!?]\s+/, "") : stagePhase === "review" || stagePhase === "validation" ? decision.thesis : "";
  const fallback = (run.packet?.ai_mode ?? "").includes("fallback") || !!traceStep(run.trace, "ai_allocator_fallback");
  const when = run.progress?.started_at ?? run.trace?.started_at;
  const recordedLabel = when ? dateTime(when) : "";
  const stepIdx = STEPS.findIndex(([k]) => k === stagePhase);
  const jump = (k: FieldPhase) => {
    if (live) return;
    const i = events.findIndex((e) => e.phase === k);
    if (i >= 0) {
      setCursor(i);
      setPaused(true);
    }
  };
  return (
    <>
      <nav className="lm-steps" aria-label="Analyze stages">
        {STEPS.map(([k, label], i) => (
          <button key={k} type="button" disabled={live || !events.some((e) => e.phase === k)} aria-current={i === stepIdx} className={i < stepIdx ? "done" : ""} onClick={() => jump(k)}>
            {label}
          </button>
        ))}
      </nav>
      <div className="lm-runp">
        <div className="ey">{live ? `Analyzing ${name}, ${MODE_NAME[mode]}` : recordedLabel ? `${name}, Run Of ${recordedLabel}` : name}</div>
        <h2>{run.waiting && !current ? "Starting Analyze" : line.title}</h2>
        {line.detail ? <p className="lm-lead">{line.detail}</p> : null}
        {counter ? <p className="lm-lead">{n(counter.current)} Of {n(counter.total)}</p> : null}
        <div className="lm-stats" style={{ margin: "10px 0 0" }}>
          {stats.filter(([v]) => v != null).map(([v, l]) => (
            <div key={l}><b>{n(v)}</b><span>{l}</span></div>
          ))}
        </div>
        {picks?.some((p) => p.side === "cand" && p.move != null) ? <p className="lm-lead">Arranged by 5 day move, biggest gain at the top.</p> : null}
        {run.connectionError ? <p className="lm-warn" role="alert"><b>Lost Touch With The Server</b> {run.connectionError}. The run itself isn’t affected.</p> : null}
        {run.failed ? (
          <p className="lm-warn" role="alert"><b>The Run Stopped</b> The PM did not produce a valid plan. What was recorded stays on screen.</p>
        ) : null}
        {fallback && !live ? (
          <p className="lm-warn" role="alert">
            <b>PM Analysis Unavailable, This Is The Fallback</b>
            {reviewable ? "Only the protective-sell fallback produced proposals, so review them one by one." : "The protective-sell fallback produced none. This is not a PM decision to hold."} {string(traceStep(run.trace, "ai_allocator_fallback")?.reason)}
          </p>
        ) : null}
        {run.sealing && !run.failed ? <p className="lm-lead">Recording the result…</p> : null}
        <div className="lm-acts">
          {finished && reviewable ? (
            <a className="lm-btn pri" href={to.review(pid, undefined, mode)} style={{ textDecoration: "none" }}>
              Review {reviewable} {reviewable === 1 ? "Trade" : "Trades"}
            </a>
          ) : null}
          <button type="button" className="lm-btn" aria-pressed={secs} onClick={() => setSecs(!secs)}>Securities</button>
          {!live && events.length > 1 ? (
            cursor == null || (atFrontier && !paused) ? (
              <button
                type="button"
                className="lm-btn"
                onClick={() => {
                  setCursor(0);
                  setPaused(false);
                }}
              >
                Watch Again
              </button>
            ) : (
              <>
                <button type="button" className="lm-btn" disabled={at === 0} onClick={() => setCursor(Math.max(0, at - 1))}>Back</button>
                <button type="button" className="lm-btn" onClick={() => setPaused(!paused)}>{paused ? "Resume" : "Pause"}</button>
                <button
                  type="button"
                  className="lm-btn"
                  onClick={() => {
                    setCursor(null);
                    setPaused(false);
                  }}
                >
                  Skip Ahead
                </button>
              </>
            )
          ) : null}
          <button type="button" className="lm-btn" onClick={onClose}>{live ? "Back To The Desk" : "Close"}</button>
        </div>
        {live ? <p className="lm-note">The run keeps going if you leave. Nothing trades until you approve it.</p> : finished && !reviewable && !fallback ? <p className="lm-note">This run left no trades waiting.</p> : null}
      </div>
      {say && !secs ? <p className="lm-say" key={stagePhase}>{say.length > 300 ? `${say.slice(0, 300)}…` : say}</p> : null}
      {secs ? (
        <aside className="lm-rpanel" aria-label="Securities in this run">
          <div className="pscroll">
            <h2>Securities</h2>
            <p className="lm-lead" style={{ marginTop: 2 }}>{allCandidates.length ? `${allCandidates.length} candidates reached the PM on this run.` : "No candidate list was recorded for this run."}</p>
            {proposals.length ? (
              <>
                <h3>What The PM Proposed</h3>
                {proposals.map((p) => (
                  <details key={p.id} className="lm-dt" open={focus === p.ticker}>
                    <summary>
                      {p.ticker}, {titleWords(p.action)}
                      {p.status === "rejected" ? ", Stopped" : p.status === "modified" ? ", Changed By The Validator" : ""}
                    </summary>
                    <p className="lm-lead" style={{ margin: "4px 0 8px" }}>{p.rationale || "No reasoning was recorded."}</p>
                    {p.validation ? <p className="lm-note" style={{ margin: "0 0 8px" }}>{p.validation}</p> : null}
                  </details>
                ))}
              </>
            ) : null}
            {allCandidates.length ? (
              <>
                <h3>Candidates</h3>
                <table className="lm-tb">
                  <thead><tr><th>Ticker</th><th>Sector</th>{hasMoves ? <th className="r">5 Day</th> : null}<th className="r">Raw score</th></tr></thead>
                  <tbody>
                    {allCandidates.map((c) => (
                      <tr key={c.ticker} className={focus === c.ticker ? "on" : undefined} tabIndex={0} onClick={() => { location.hash = to.position(pid, c.ticker, "watchlist"); }} onKeyDown={(e) => { if (e.key === "Enter") location.hash = to.position(pid, c.ticker, "watchlist"); }}>
                        <td style={{ fontWeight: 600 }}>{c.ticker}</td>
                        <td>{c.sector}</td>
                        {hasMoves ? <td className={`r ${c.move == null ? "" : c.move >= 0 ? "pos" : "neg"}`}>{c.move == null ? "" : signedPct(c.move)}</td> : null}
                        <td className="r">{c.score == null ? "" : c.score.toFixed(1)}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </>
            ) : null}
          </div>
        </aside>
      ) : null}
    </>
  );
}
