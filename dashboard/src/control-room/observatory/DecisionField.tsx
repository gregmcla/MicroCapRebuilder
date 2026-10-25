import {
  useEffect,
  useMemo,
  useRef,
  useState,
  type CSSProperties,
} from "react";
import type { AnalyzeProgressDoc } from "../../lib/api";
import type { PortfolioState, WatchlistData } from "../../lib/types";
import type { DecisionTraceDoc, PendingSlot } from "../lib/types";
import { play, type SoundCue } from "../../lib/sounds";
import { mss, num } from "../lib/format";
import { to, type AnalysisMode } from "../router";
import {
  candidatesAt,
  fieldEvents,
  fieldProposals,
  finite,
  pmDecision,
  projectBook,
  stageNumber,
  string,
  traceStep,
  type FieldEvent,
  type FieldPhase,
} from "./fieldModel";
import FieldScene from "./FieldScene";
import PmColumn, { type PmView } from "./PmColumn";
import { useAttentionDirector } from "./useAttentionDirector";
import AnalysisFallbackNotice from "./AnalysisFallbackNotice";
import "./decision-field.css";

export interface DecisionFieldProps {
  pid: string;
  name: string;
  mode: AnalysisMode;
  book?: PortfolioState;
  watchlist?: WatchlistData;
  watchlistError?: string;
  scanUniverse?: number | null;
  scanAt?: string | null;
  universeName?: string;
  progress?: AnalyzeProgressDoc;
  trace?: DecisionTraceDoc;
  packet?: PendingSlot;
  running: boolean;
  waiting: boolean;
  sealing: boolean;
  failed: boolean;
  loading?: boolean;
  connectionError?: string | null;
}
const modeLabel: Record<AnalysisMode, string> = {
  full: "Full",
  buys_only: "Buys only",
  sells_only: "Sells only",
};
const cues: Record<string, SoundCue> = {
  book: "book",
  discovery: "market",
  pm: "pmBegin",
  validation: "decisionLock",
  review: "analyzeComplete",
};
const steps: [FieldPhase, string][] = [
  ["book", "Book"],
  ["discovery", "Board"],
  ["pm", "PM"],
  ["validation", "Validate"],
  ["review", "Decision"],
];

function useRunClock(
  running: boolean,
  startedAt: string | undefined,
  elapsedMs: number | undefined,
) {
  const [now, setNow] = useState<number | null>(null);
  useEffect(() => {
    if (!running) return;
    const timer = window.setInterval(() => setNow(Date.now()), 1000);
    return () => window.clearInterval(timer);
  }, [running]);
  const origin = Date.parse(startedAt ?? "");
  return running && now !== null && Number.isFinite(origin)
    ? Math.max(elapsedMs ?? 0, now - origin)
    : (elapsedMs ?? 0);
}

/** Backend titles arrive in capitals ("PM DELIBERATING"); show sentence case. */
function eventTitle(title: string | undefined) {
  return title
    ?.toLowerCase()
    .replace(/^./, (letter) => letter.toUpperCase())
    .replace(/\bpm\b/gi, "PM");
}

/** One timeline: the five stages (click to jump), single-event stepping, and
 * replay. It replaces the stage tabs, the narrative bar and the event log. */
function StageTimeline({
  events,
  index,
  phase,
  atFrontier,
  running,
  replaying,
  onStep,
  onReplay,
  onLatest,
}: {
  events: FieldEvent[];
  index: number;
  phase: FieldPhase;
  atFrontier: boolean;
  running: boolean;
  replaying: boolean;
  onStep: (i: number) => void;
  onReplay: () => void;
  onLatest: () => void;
}) {
  const at = steps.findIndex(([id]) => id === phase);
  const current = events[index];
  return (
    <footer className="df-timeline">
      <ol className="df-stages" aria-label="Analysis stages">
        {steps.map(([id, label], i) => {
          const target = events.findIndex((e) => e.phase === id);
          const reached = target >= 0 ? events[target].atMs : null;
          return (
            <li key={id}>
              <button
                type="button"
                disabled={target < 0}
                aria-current={phase === id ? "step" : undefined}
                className={target >= 0 && at > i ? "is-past" : ""}
                onClick={() => onStep(target)}
              >
                <b>{label}</b>
                <time>{reached === null ? "" : mss(reached / 1000)}</time>
              </button>
            </li>
          );
        })}
      </ol>
      <div className="df-timeline-actions">
        <button
          type="button"
          aria-label="Previous event"
          disabled={index <= 0}
          onClick={() => onStep(index - 1)}
        >
          ‹
        </button>
        <span className="df-event-now" aria-live="polite">
          {events.length ? (
            <>
              <b>
                {Math.max(0, index + 1)} / {events.length}
              </b>{" "}
              {eventTitle(current?.title)}
            </>
          ) : (
            "No events yet"
          )}
        </span>
        <button
          type="button"
          aria-label="Next event"
          disabled={atFrontier}
          onClick={() => onStep(index + 1)}
        >
          ›
        </button>
        {!running && events.length > 1 && (
          <button type="button" onClick={onReplay}>
            {replaying ? "Pause replay" : "Replay events"}
          </button>
        )}
        {!atFrontier && (
          <button type="button" className="df-return" onClick={onLatest}>
            {running ? "Return to live" : "Latest event"}
          </button>
        )}
      </div>
    </footer>
  );
}

export default function DecisionField({
  pid,
  name,
  mode,
  book,
  watchlist,
  watchlistError,
  scanUniverse,
  scanAt,
  universeName,
  progress,
  trace,
  packet,
  running,
  waiting,
  sealing,
  failed,
  loading = false,
  connectionError,
}: DecisionFieldProps) {
  const events = useMemo(() => fieldEvents(progress, trace), [progress, trace]);
  const [cursor, setCursor] = useState<number | null>(null);
  const [selected, setSelected] = useState<string | null>(null);
  const [scrub, setScrub] = useState(100);
  const [replaying, setReplaying] = useState(false);
  const [browsing, setBrowsing] = useState(false);
  const [immersive, setImmersive] = useState(false);
  const column = useRef<HTMLElement>(null);
  const field = useRef<HTMLElement>(null);
  useEffect(() => {
    if (!immersive) return;
    const chrome = [
      ...(field.current?.closest(".cr-root")?.querySelectorAll<HTMLElement>(
        ".topbar, .bottomstrip",
      ) ?? []),
    ];
    const previous = chrome.map((element) => element.inert);
    chrome.forEach((element) => { element.inert = true; });
    return () => {
      chrome.forEach((element, i) => { element.inert = previous[i]; });
    };
  }, [immersive]);
  // Stacked (phone) layout: bring the column to a ticker that was tapped in the
  // field. Desktop never moves focus or scrolls; the column is always on screen.
  useEffect(() => {
    if (!selected || !window.matchMedia("(max-width: 900px)").matches) return;
    const frame = requestAnimationFrame(() =>
      column.current?.scrollIntoView({ block: "start", behavior: "smooth" }),
    );
    return () => cancelAnimationFrame(frame);
  }, [selected]);
  useEffect(() => {
    const escape = (event: KeyboardEvent) => {
      if (event.key !== "Escape") return;
      if (selected) setSelected(null);
      else if (browsing) setBrowsing(false);
      else setImmersive(false);
    };
    window.addEventListener("keydown", escape);
    return () => window.removeEventListener("keydown", escape);
  }, [selected, browsing]);
  const [receipt, setReceipt] = useState({ signature: "", at: 0, pulse: 0 });
  const index =
    cursor === null ? events.length - 1 : Math.min(cursor, events.length - 1);
  const current = events[index];
  const observed = useMemo(() => events.slice(0, index + 1), [events, index]);
  const scenePhase = current?.phase ?? "book";
  const atFrontier = cursor === null || index === events.length - 1;
  const candidates = useMemo(() => candidatesAt(observed), [observed]);
  const allCandidates = useMemo(() => candidatesAt(events), [events]);
  const allProposals = useMemo(
    () => fieldProposals(trace, packet),
    [trace, packet],
  );
  const canShowValidation = observed.some((e) =>
    /^(done|ai_allocator_validate|result_assemble):/.test(e.id),
  );
  const proposals =
    canShowValidation && !running && !waiting && !failed ? allProposals : [];
  const held = useMemo(
    () => (book?.positions ?? []).map((p) => p.ticker),
    [book],
  );
  const projection = useMemo(
    () => projectBook(book, allProposals, !!packet),
    [book, allProposals, packet],
  );
  const outputVisible = observed.some((e) =>
    ["pm", "validation", "review"].includes(e.phase),
  );
  const retainedSummary = progress?.thinking || "";
  const recordedDraft =
    string(traceStep(trace, "ai_allocator_parse")?.journal_draft) ||
    packet?.pending_journal?.draft ||
    "";
  const providerAttempts = (trace?.steps ?? []).filter(
    (s) => (s.step_name ?? s.name) === "ai_allocator_call",
  );
  const rawResponse = string(
    traceStep(trace, "ai_allocator_call")?.raw_response,
  );
  const decision = useMemo(
    () => pmDecision(trace, packet, events),
    [trace, packet, events],
  );
  // Playback walks the provider summary when one was kept, else the PM's own
  // written decision (thesis, then each trade's reasoning); the raw response
  // only when neither exists.
  const decisionProse = [
    decision.thesis,
    ...proposals.filter((p) => p.rationale).map((p) => `${p.ticker}: ${p.rationale}`),
  ]
    .filter(Boolean)
    .join("\n\n");
  const output = outputVisible
    ? retainedSummary || decisionProse || recordedDraft || rawResponse
    : "";
  const recordedText = retainedSummary || recordedDraft;
  const recordedLabel = retainedSummary
    ? running
      ? "Provider summary of its reasoning · live window"
      : "Provider summary of its reasoning · final window kept after the run"
    : recordedDraft
      ? "Journal draft written with this decision · unverified intent"
      : "The PM’s written decision";
  const known = [
    ...new Set([
      ...(watchlist?.candidates ?? []).map((c) => c.ticker),
      ...candidates.map((c) => c.ticker),
      ...held,
      ...proposals.map((p) => p.ticker),
      ...observed.flatMap((e) =>
        e.id.startsWith("pm_decided:")
          ? [
              ...(Array.isArray(e.payload.buy_tickers)
                ? e.payload.buy_tickers
                : []),
              ...(Array.isArray(e.payload.sell_tickers)
                ? e.payload.sell_tickers
                : []),
            ].filter((t): t is string => typeof t === "string" && !!t)
          : [],
      ),
    ]),
  ];
  const knownKey = known.join("|");
  const knownSet = useMemo(() => new Set(knownKey.split("|")), [knownKey]);
  const attention = useAttentionDirector({
    text: output,
    knownKey,
    run: progress?.started_at ?? trace?.trace_id ?? "pending",
    storageKey: `mcr-attention:${pid}:${mode}`,
    live: running && atFrontier && outputVisible,
    enabled: outputVisible && !failed,
    autoPlay: replaying && scenePhase === "pm",
  });
  const mentions = attention.beat?.tickers ?? [];
  const visualPhase = attention.viewing ? "pm" : scenePhase;
  const pendingReveal = [...observed]
    .reverse()
    .find((e) => e.id.startsWith("pm_decided:"));
  const proposedMentions =
    pendingReveal && !canShowValidation
      ? [
          ...(Array.isArray(pendingReveal.payload.buy_tickers)
            ? pendingReveal.payload.buy_tickers.map((t) => ({
                ticker: String(t),
                action: "BUY",
              }))
            : []),
          ...(Array.isArray(pendingReveal.payload.sell_tickers)
            ? pendingReveal.payload.sell_tickers.map((t) => ({
                ticker: String(t),
                action: "SELL",
              }))
            : []),
        ]
      : [];
  const parsedCount =
    finite(trace?.final_summary?.total_proposed) ??
    packet?.summary?.total_proposed ??
    stageNumber(events, "proposed");
  const fallback =
    traceStep(trace, "ai_allocator_fallback") ||
    string(packet?.ai_mode).includes("fallback") ||
    string(
      events.find((e) => e.id.startsWith("done:"))?.payload.ai_mode,
    ).includes("fallback");
  const isComplete =
    !running &&
    !waiting &&
    !sealing &&
    !failed &&
    (!!trace || !!packet || progress?.status === "complete");
  const isHold = isComplete && parsedCount === 0 && !fallback;
  const focused =
    selected && known.includes(selected)
      ? selected
      : isHold
        ? null
        : (mentions[0] ??
          proposals[0]?.ticker ??
          candidates[0]?.ticker ??
          null);
  const universe =
    stageNumber(observed, "universe") ?? stageNumber(observed, "tickers");
  const displayUniverse = universe ?? scanUniverse ?? null;
  const universeSource =
    universe !== null
      ? "This run"
      : scanUniverse != null
        ? "Latest scan"
        : "Awaiting scan";
  const survivorCount = stageNumber(observed, "survivors");
  const candidateCount =
    stageNumber(observed, "candidates") ??
    stageNumber(observed, "top_n_selected");
  const scoring =
    atFrontier && running ? progress?.counters?.scoring : undefined;
  const elapsed = useRunClock(
    running,
    progress?.started_at,
    progress?.elapsed_ms ?? trace?.duration_ms,
  );
  const traceValidated = Array.isArray(
    traceStep(trace, "ai_allocator_validate")?.validations,
  );
  const passed = traceValidated
    ? proposals.filter((p) => p.status === "passed" || p.status === "modified")
        .length
    : packet?.summary
      ? packet.summary.approved + packet.summary.modified
      : null;
  const rejected = traceValidated
    ? proposals.filter((p) => p.status === "rejected").length
    : (packet?.summary?.vetoed ?? null);
  const validationKnown = passed !== null && rejected !== null;
  const readyCount = allProposals.filter(
    (p) => p.inPacket && (p.status === "passed" || p.status === "modified"),
  ).length;
  const showProposed =
    projection.available && canShowValidation && !!packet && !running;
  const signature = `${current?.id ?? ""}|${attention.beat?.id ?? ""}|${scoring?.current ?? ""}`;
  const wasLive = useRef(running || waiting);
  const lastCue = useRef<string | null>(null);
  const previousSignature = useRef<string | null>(null);

  // Receipt-driven finite animation. A quiet provider does not drive a fake
  // pulse; a rolling 6k summary is detected by content, not its fixed length.
  useEffect(() => {
    if (previousSignature.current === signature) return;
    const hadPrevious = previousSignature.current !== null;
    previousSignature.current = signature;
    const frame = requestAnimationFrame(() =>
      setReceipt((old) => ({
        signature,
        at: performance.now(),
        pulse: old.pulse + 1,
      })),
    );
    if (running) wasLive.current = true;
    if (wasLive.current && atFrontier) {
      const cueKey = failed ? "failed" : (current?.phase ?? "book");
      if (lastCue.current !== cueKey) {
        if (failed) play("analyzeError");
        else if (current) play(cues[current.phase]);
        lastCue.current = cueKey;
      } else if (running && hadPrevious && progress?.thinking) play("pmBurst");
    }
    return () => cancelAnimationFrame(frame);
  }, [signature, running, atFrontier, current, failed, progress?.thinking]);

  useEffect(() => {
    if (
      !replaying ||
      running ||
      (scenePhase === "pm" && attention.available && !attention.done)
    )
      return;
    const timer = window.setTimeout(() => {
      if (index >= events.length - 1) {
        setReplaying(false);
        setCursor(null);
      } else setCursor(index + 1);
    }, 1700);
    return () => window.clearTimeout(timer);
  }, [
    replaying,
    running,
    index,
    events.length,
    scenePhase,
    attention.available,
    attention.done,
  ]);

  const selectEvent = (i: number) => {
    setReplaying(false);
    attention.stop();
    setCursor(i);
  };
  const selectName = (ticker: string) =>
    setSelected((s) => (s === ticker ? null : ticker));
  const stepTo = (i: number) => {
    if (i >= events.length - 1) {
      setReplaying(false);
      attention.stop();
      setCursor(null);
    } else selectEvent(Math.max(0, i));
  };
  const failure = string(
    [...events].reverse().find((e) => e.id.startsWith("failed:"))?.payload
      .error,
  );
  const eventHeading = eventTitle(current?.title);
  const heading = waiting
    ? "Starting analysis"
    : loading
      ? "Loading run evidence"
      : failed
        ? "Analysis stopped"
        : sealing
          ? "Resolving the decision packet"
          : !current
            ? "No recorded analysis"
            : !atFrontier
              ? eventHeading
              : isComplete
                ? fallback
                  ? "PM analysis unavailable"
                  : isHold
                    ? "Hold decision recorded"
                    : packet
                      ? "Decision ready for review"
                      : "Decision recorded"
                : eventHeading;
  const detail = waiting
    ? "Waiting for this run’s first backend event."
    : loading
      ? "Retrieving the book and the latest recorded run."
      : failed
        ? failure ||
          "The backend reported a failure. The observed run remains below."
        : sealing
          ? "The field stays here while this run’s trace and review packet are retrieved."
          : isComplete && fallback
            ? "Provider failure · analysis ended with a fallback result."
            : (current?.detail ??
              "Start Analyze from portfolio commands to form a new decision.");
  const packetStatus = packet
    ? packet.retry_state
      ? "Remaining packet · earlier fills may exist"
      : "Proposals only · nothing has traded in this analysis"
    : trace?.execute_step
      ? "Recorded analysis · execution details are in the trace"
      : "Recorded analysis · no execution is implied";
  const pendingTickers = proposedMentions;
  const pmView: PmView =
    waiting || loading || (!current && !failed)
      ? "pending"
      : failed && atFrontier
        ? "failed"
        : attention.viewing
          ? "thinking"
          : visualPhase === "book" || visualPhase === "discovery"
            ? "before"
            : visualPhase === "pm"
              ? "thinking"
              : visualPhase === "validation"
                ? canShowValidation && !running
                  ? "decision"
                  : "thinking"
                : sealing
                  ? "pending"
                  : "decision";
  const fallbackReason =
    string(traceStep(trace, "ai_allocator_fallback")?.reason) ||
    string(traceStep(trace, "ai_allocator_fallback")?.error);

  return (
    <main
      ref={field}
      className={`decision-field ${immersive ? "field-immersive" : ""} ${running ? "is-live" : ""} ${failed ? "is-failed" : ""}`}
      aria-label={`${name} Analyze decision field`}
    >
      <header className="df-header">
        <div className="df-identity">
          <a href={to.commands(pid)} aria-label={`Return to ${name} commands`}>
            ← {name}
          </a>
          <span>{modeLabel[mode]} Analyze</span>
          <span className={`df-run-state ${failed ? "fault" : ""}`}>
            <i />
            {failed
              ? "STOPPED"
              : running
                ? "LIVE"
                : waiting
                  ? "STARTING"
                  : loading
                    ? "LOADING"
                    : isComplete
                      ? "RECORDED"
                      : sealing
                        ? "FINALIZING"
                        : "IDLE"}
          </span>
        </div>
        <div className="df-header-meta">
          <button type="button" className="df-focus-toggle" aria-pressed={immersive} onClick={() => setImmersive(!immersive)}>
            {immersive ? "↙ Exit focus" : "⤢ Focus view"}
          </button>
          {progress?.started_at || trace?.started_at ? (
            <time>
              {new Date(
                progress?.started_at ?? trace?.started_at ?? "",
              ).toLocaleString([], {
                month: "short",
                day: "numeric",
                hour: "2-digit",
                minute: "2-digit",
              })}
            </time>
          ) : null}
          <span>
            {running ? "Elapsed" : "Duration"}{" "}
            <b>{elapsed ? mss(elapsed / 1000) : "—"}</b>
          </span>
        </div>
      </header>
      <div className="df-workspace">
        <section className="df-main">
          <div className="df-overview">
            <div className="df-chapter" aria-live="polite">
              <div className="df-eyebrow">
                Observatory <span>/</span> Decision field
                {!atFrontier && <b> · Earlier event</b>}
              </div>
              <h1>{attention.viewing ? "Following recorded PM output" : heading}</h1>
              <p>{detail}</p>
            </div>
            <div className="df-metrics">
              <div>
                <span>Universe</span>
                <b>{displayUniverse === null ? "—" : num(displayUniverse)}</b>
                <small>
                  {universeSource}
                  {universeName ? ` · ${universeName.replace(/_/g, " ")}` : ""}
                </small>
                {survivorCount !== null && (
                  <small>→ {num(survivorCount)} prefiltered</small>
                )}
              </div>
              <div>
                <span>Watchlist</span>
                <b>{watchlist ? num(watchlist.total) : "—"}</b>
                <small>{watchlistError ?? "Current board"}</small>
              </div>
              <div>
                <span>{scoring ? "Scored" : "Candidates"}</span>
                <b>
                  {scoring
                    ? `${num(scoring.current)} / ${scoring.total === null ? "—" : num(scoring.total)}`
                    : candidateCount !== null
                      ? num(candidateCount)
                      : candidates.length
                        ? num(candidates.length)
                        : "—"}
                </b>
              </div>
              <div>
                <span>
                  {canShowValidation ? "Validated / rejected" : "Provider output"}
                </span>
                <b>
                  {canShowValidation
                    ? validationKnown
                      ? `${passed} / ${rejected}`
                      : "—"
                    : outputVisible && progress?.output_chars
                      ? `${num(progress.output_chars)} chars`
                      : "—"}
                </b>
              </div>
              {running && progress?.typical_call_ms && (
                <div className="df-typical">
                  <span>Typical PM call</span>
                  <b>
                    {mss(progress.typical_call_ms.p25 / 1000)}–
                    {mss(progress.typical_call_ms.p75 / 1000)}
                  </b>
                  <small>
                    {progress.typical_call_ms.n} past calls · not an ETA
                  </small>
                </div>
              )}
            </div>
          </div>
          {isComplete && fallback && (
            <AnalysisFallbackNotice
              reason={fallbackReason}
              hasProposals={(parsedCount ?? 0) > 0}
            />
          )}
          {connectionError && (
            <div className="df-source-error" role="alert">
              Data connection: {connectionError}. Last received information
              remains visible.
            </div>
          )}
          {scoring && scoring.total !== null && scoring.total > 0 && (
            <div
              className="df-score-track"
              role="progressbar"
              aria-label="Discovery scoring"
              aria-valuemin={0}
              aria-valuemax={scoring.total}
              aria-valuenow={scoring.current}
            >
              <i
                style={{
                  width: `${Math.min(100, (scoring.current / scoring.total) * 100)}%`,
                }}
              />
            </div>
          )}
          <FieldScene
            failed={failed}
            fallback={!!fallback && isComplete && atFrontier}
            pid={pid}
            phase={visualPhase}
            candidates={candidates}
            candidateCount={candidateCount}
            held={held}
            proposals={attention.viewing ? [] : proposals}
            attention={attention.beat}
            recentAttention={attention.recent}
            attentionLabel={attention.label}
            proposedMentions={attention.viewing ? [] : proposedMentions}
            mentions={outputVisible ? mentions : []}
            selected={focused}
            onSelect={selectName}
            projection={projection}
            scrub={scrub}
            showProposed={showProposed && !attention.viewing}
            universe={displayUniverse}
            universeSource={universeSource}
            watchlist={watchlist?.candidates}
            watchlistError={watchlistError}
            scanAt={scanAt}
            active={
              !failed && !loading && (running || replaying || attention.playing)
            }
            name={name}
            survivors={survivorCount}
            pulse={receipt.pulse}
            emptyLabel={
              waiting
                ? "Awaiting run"
                : candidateCount === 0
                  ? "No candidates reported"
                  : "No names reported"
            }
          />
          <div className="df-below-scene">
            {showProposed ? (
              <label className="df-scrub">
                Current{" "}
                <input
                  type="range"
                  min="0"
                  max="100"
                  step="1"
                  value={scrub}
                  onChange={(e) => setScrub(Number(e.target.value))}
                  aria-label="Compare current and proposed allocation"
                />{" "}
                Proposed <b>{scrub}%</b>
              </label>
            ) : (
              <p>
                {running
                  ? outputVisible
                    ? "Light paths follow names in provider output. Mentions do not imply proposals."
                    : "The field advances when backend evidence arrives."
                  : "Current holdings are reference only; the event trail belongs to this recorded run."}
              </p>
            )}
            {showProposed && <p>{projection.reason}</p>}
          </div>
        </section>
        <PmColumn
          pid={pid}
          mode={mode}
          view={pmView}
          running={running}
          waiting={waiting}
          loading={loading}
          sealing={sealing}
          isComplete={isComplete}
          isHold={isHold}
          fallback={!!fallback}
          fallbackReason={fallbackReason}
          failure={failure}
          thinking={retainedSummary}
          recordedText={recordedText}
          recordedLabel={recordedLabel}
          narrativeText={output}
          outputChars={progress?.output_chars ?? null}
          typicalCall={progress?.typical_call_ms}
          decision={decision}
          proposals={proposals}
          pendingTickers={pendingTickers}
          projection={projection}
          showProposed={showProposed}
          packet={packet}
          packetStatus={packetStatus}
          readyCount={readyCount}
          attempts={providerAttempts}
          traceId={trace?.trace_id}
          book={book}
          candidates={allCandidates}
          candidateCount={candidateCount}
          watchlist={watchlist}
          known={knownSet}
          held={held}
          mentions={mentions}
          beat={attention.viewing || running ? attention.beat : null}
          narrative={{
            available: !running && attention.available && outputVisible,
            playing: attention.playing,
            viewing: attention.viewing,
            progress: attention.progress,
            toggle: attention.toggle,
            stop: () => {
              attention.stop();
              setReplaying(false);
            },
          }}
          selected={selected}
          browsing={browsing}
          onSelect={selectName}
          onCloseCard={() => setSelected(null)}
          onBrowse={setBrowsing}
          columnRef={column}
        />
      </div>
      <StageTimeline
        events={events}
        index={index}
        phase={visualPhase}
        atFrontier={atFrontier}
        running={running}
        replaying={replaying}
        onStep={stepTo}
        onReplay={() => {
          if (replaying) {
            setReplaying(false);
            attention.stop();
          } else {
            setCursor(0);
            setReplaying(true);
          }
        }}
        onLatest={() => {
          setCursor(null);
          setReplaying(false);
          attention.stop();
        }}
      />
      <span
        className="df-motion-token"
        style={{ "--receipt-pulse": receipt.pulse } as CSSProperties}
        aria-hidden="true"
      />
    </main>
  );
}
