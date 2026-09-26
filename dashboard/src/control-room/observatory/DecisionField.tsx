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
import { mss, num, usd } from "../lib/format";
import { to, type AnalysisMode } from "../router";
import {
  candidatesAt,
  fieldEvents,
  fieldProposals,
  finite,
  mentionExcerpt,
  projectBook,
  stageNumber,
  string,
  traceStep,
  type FieldEvent,
  type FieldPhase,
} from "./fieldModel";
import FieldScene from "./FieldScene";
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
  ["discovery", "Discovery"],
  ["pm", "PM output"],
  ["validation", "Validation"],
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

function EventRail({
  events,
  index,
  onSelect,
}: {
  events: FieldEvent[];
  index: number;
  onSelect: (i: number) => void;
}) {
  const rail = useRef<HTMLDivElement>(null);
  const selected = useRef<HTMLButtonElement>(null);
  useEffect(() => {
    const container = rail.current,
      button = selected.current;
    if (!container || !button) return;
    const a = container.getBoundingClientRect(),
      b = button.getBoundingClientRect();
    if (b.left < a.left) container.scrollLeft += b.left - a.left;
    else if (b.right > a.right) container.scrollLeft += b.right - a.right;
  }, [index]);
  return (
    <div className="df-event-rail" aria-label="Observed run events" ref={rail}>
      {events.map((e, i) => (
        <button
          ref={i === index ? selected : undefined}
          key={e.id}
          type="button"
          onClick={() => onSelect(i)}
          aria-pressed={i === index}
          className={i === index ? "active" : i < index ? "seen" : ""}
        >
          <span>
            {String(i + 1).padStart(2, "0")}
            <time>{e.atMs === null ? "—" : mss(e.atMs / 1000)}</time>
          </span>
          <b>{e.title}</b>
        </button>
      ))}
    </div>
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
  const [tab, setTab] = useState<"evidence" | "output" | "book">("evidence");
  const [search, setSearch] = useState("");
  const [expanded, setExpanded] = useState(true);
  const [eventLogOpen, setEventLogOpen] = useState(false);
  const [immersive, setImmersive] = useState(false);
  const evidenceToggle = useRef<HTMLButtonElement>(null);
  const inspector = useRef<HTMLElement>(null);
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
  useEffect(() => {
    if (expanded) return;
    const frame = requestAnimationFrame(() => {
      inspector.current
        ?.querySelector<HTMLButtonElement>('[aria-selected="true"]')
        ?.focus();
      if (window.matchMedia("(max-width: 900px)").matches)
        inspector.current?.scrollIntoView({ block: "nearest" });
    });
    return () => cancelAnimationFrame(frame);
  }, [expanded]);
  useEffect(() => {
    const escape = (event: KeyboardEvent) => {
      if (event.key !== "Escape") return;
      if (!expanded) {
        setExpanded(true);
        evidenceToggle.current?.focus();
      } else setImmersive(false);
    };
    window.addEventListener("keydown", escape);
    return () => window.removeEventListener("keydown", escape);
  }, [expanded]);
  const [followOutput, setFollowOutput] = useState(true);
  const inspectorBody = useRef<HTMLDivElement>(null);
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
  const output = outputVisible
    ? retainedSummary || recordedDraft || rawResponse
    : "";
  const outputLabel = retainedSummary
    ? running
      ? "Provider summary · live window"
      : "Provider summary · retained final window"
    : recordedDraft
      ? "PM decision context · unverified intent"
      : rawResponse
        ? "Provider response · recorded output"
        : "Provider output";
  useEffect(() => {
    if (!running || tab !== "output" || !followOutput) return;
    const frame = requestAnimationFrame(() => {
      const body = inspectorBody.current;
      if (body) body.scrollTop = body.scrollHeight;
    });
    return () => cancelAnimationFrame(frame);
  }, [output, running, tab, followOutput]);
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
  const attention = useAttentionDirector({
    text: output,
    knownKey: known.join("|"),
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
  const focusedProposals = proposals.filter((p) => p.ticker === focused);
  const focusedCandidate = candidates.find((c) => c.ticker === focused);
  const focusedWatchlist = watchlist?.candidates.find(
    (c) => c.ticker === focused,
  );
  const focusedHolding = book?.positions.find((p) => p.ticker === focused);
  const excerpt = focused && output ? mentionExcerpt(output, focused) : null;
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
  const selectName = (ticker: string) => {
    setSelected((s) => (s === ticker ? null : ticker));
    setTab("evidence");
    setExpanded(false);
  };
  const failure = string(
    [...events].reverse().find((e) => e.id.startsWith("failed:"))?.payload
      .error,
  );
  const eventHeading = current?.title.toLowerCase()
    .replace(/^./, (letter) => letter.toUpperCase())
    .replace(/\bpm\b/g, "PM");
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
  const choices = [
    ...new Set([
      ...(watchlist?.candidates ?? []).map((c) => c.ticker),
      ...allCandidates.map((c) => c.ticker),
      ...held,
      ...allProposals.map((p) => p.ticker),
    ]),
  ];
  const list = choices.filter(
    (t) => known.includes(t) && t.toLowerCase().includes(search.toLowerCase()),
  );

  return (
    <main
      ref={field}
      className={`decision-field ${immersive ? "field-immersive" : ""} ${expanded ? "field-expanded" : ""} ${running ? "is-live" : ""} ${failed ? "is-failed" : ""}`}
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
          <button
            ref={evidenceToggle}
            type="button"
            className="df-view-toggle"
            aria-expanded={!expanded}
            aria-controls={`df-inspector-${pid}`}
            onClick={() => setExpanded(!expanded)}
          >
            {expanded ? "Inspect evidence ↗" : "Close evidence ×"}
          </button>
          {packet && isComplete && (
            <a
              className="df-header-review"
              href={to.review(pid, undefined, mode)}
            >
              {readyCount ? `Review ${readyCount} proposal${readyCount === 1 ? "" : "s"}` : "Open Trade Review"} →
            </a>
          )}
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
              reason={
                string(traceStep(trace, "ai_allocator_fallback")?.reason) ||
                string(traceStep(trace, "ai_allocator_fallback")?.error)
              }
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
            narrativePlaying={attention.playing}
            narrativeViewing={attention.viewing}
            narrativeAvailable={
              !running && attention.available && outputVisible
            }
            narrativeProgress={attention.progress}
            onNarrativeToggle={attention.toggle}
            onNarrativeStop={() => {
              attention.stop();
              setReplaying(false);
            }}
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
            output={output}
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
        <aside
          className="df-inspector"
          ref={inspector}
          id={`df-inspector-${pid}`}
          aria-label="Decision evidence inspector"
        >
          <div className="df-tabs" role="tablist" aria-label="Inspect the run">
            {(
              [
                ["evidence", "Evidence"],
                ["output", "PM output"],
                ["book", "Book"],
              ] as const
            ).map(([id, label]) => (
              <button
                key={id}
                id={`df-tab-${pid}-${id}`}
                type="button"
                role="tab"
                aria-selected={tab === id}
                aria-controls={`df-pane-${pid}-${id}`}
                onClick={() => setTab(id)}
              >
                {label}
                {id === "output" && running && retainedSummary ? (
                  <i className="df-output-dot" />
                ) : null}
              </button>
            ))}
            <button type="button" className="df-inspector-close" aria-label="Close evidence" onClick={() => { setExpanded(true); evidenceToggle.current?.focus(); }}>×</button>
          </div>
          <div
            className="df-inspector-body"
            ref={inspectorBody}
            onScroll={(e) => {
              if (tab === "output" && running)
                setFollowOutput(
                  e.currentTarget.scrollHeight -
                    e.currentTarget.scrollTop -
                    e.currentTarget.clientHeight <
                    60,
                );
            }}
            role="tabpanel"
            id={`df-pane-${pid}-${tab}`}
            aria-labelledby={`df-tab-${pid}-${tab}`}
          >
            {tab === "evidence" && (
              <>
                <div className="df-evidence-title">
                  <span className="df-eyebrow">
                    {selected ? "Pinned security" : "In focus"}
                  </span>
                  {selected && (
                    <button type="button" onClick={() => setSelected(null)}>
                      Unpin
                    </button>
                  )}
                </div>
                <h2>{focused ?? (isHold ? "Hold" : "Run evidence")}</h2>
                {focused && (
                  <div className="df-security-facts">
                    {focusedWatchlist && (
                      <span>
                        Current watchlist ·{" "}
                        <b>{focusedWatchlist.score.toFixed(1)}</b>
                      </span>
                    )}
                    {focusedCandidate?.score != null && (
                      <span>
                        Score <b>{focusedCandidate.score.toFixed(1)}</b>
                      </span>
                    )}
                    {focusedHolding && (
                      <span>
                        Held{" "}
                        <b>
                          {usd(focusedHolding.market_value, { compact: true })}
                        </b>
                      </span>
                    )}
                    {focusedWatchlist && !focusedCandidate && (
                      <span>{focusedWatchlist.sector}</span>
                    )}
                    {focusedCandidate?.sector && (
                      <span>{focusedCandidate.sector}</span>
                    )}
                  </div>
                )}
                {excerpt ? (
                  <div className="df-excerpt" key={focused}>
                    <span className="df-eyebrow">
                      Mention in{" "}
                      {retainedSummary ? "provider summary" : "recorded output"}
                    </span>
                    <blockquote>{excerpt}</blockquote>
                    <small>
                      A text mention, not a structured recommendation.
                    </small>
                  </div>
                ) : (
                  <p className="df-quiet">
                    {focused
                      ? "No mention of this security in the available output window."
                      : running
                        ? "Candidate names and provider output appear as they arrive."
                        : isHold
                          ? "The recorded run proposed no actions."
                          : "Select a named security to inspect its evidence."}
                  </p>
                )}
                {focusedProposals.map((p) => (
                  <article
                    className={`df-proposal ${p.status}`}
                    key={`${pid}:${p.id}`}
                  >
                    <div>
                      <b>
                        {p.action} {p.ticker}
                      </b>
                      <span>
                        {p.status === "passed"
                          ? "VALIDATED"
                          : p.status.toUpperCase()}
                      </span>
                    </div>
                    <p className="df-terms">
                      {p.shares === null ? "—" : num(p.shares)} shares
                      {p.price === null
                        ? ""
                        : ` · ${usd(p.price, { cents: true })} proposal price`}
                    </p>
                    <h3>Validator record</h3>
                    <p>{p.validation}</p>
                    {p.rationale && (
                      <>
                        <h3>PM rationale</h3>
                        <p>{p.rationale}</p>
                      </>
                    )}
                    <code>{p.id}</code>
                    {packet && !p.inPacket && (
                      <small>
                        Recorded result · not in the current review packet
                      </small>
                    )}
                  </article>
                ))}
                {!focusedProposals.length && canShowValidation && focused && (
                  <p className="df-quiet">
                    No proposal for this name in the available records.
                  </p>
                )}
                <div className="df-name-picker">
                  <label htmlFor={`df-find-${pid}`}>
                    Inspect a security <span>{known.length}</span>
                  </label>
                  {known.length > 12 && (
                    <input
                      id={`df-find-${pid}`}
                      type="search"
                      placeholder="Find ticker"
                      value={search}
                      onChange={(e) => setSearch(e.target.value)}
                    />
                  )}
                  <div>
                    {list.map((t) => (
                      <button
                        type="button"
                        key={`${pid}:${t}:pick`}
                        aria-pressed={focused === t}
                        onClick={() => selectName(t)}
                      >
                        {t}
                        {proposals.some(
                          (p) => p.ticker === t && p.status === "rejected",
                        )
                          ? " ×"
                          : ""}
                      </button>
                    ))}
                  </div>
                </div>
              </>
            )}
            {tab === "output" && (
              <>
                <span className="df-eyebrow">{outputLabel}</span>
                <p className="df-output-note">
                  {running
                    ? "The backend retains a rolling summary window of up to 6,000 characters. Quiet intervals mean no new output has arrived."
                    : "This is the available final text, not a reconstruction of token-by-token deliberation."}
                </p>
                {providerAttempts.map((attempt, index) => {
                  const usage = attempt.usage as Record<string, unknown> | undefined;
                  const measured = (value: unknown) => typeof value === "number" ? num(value) : "unavailable";
                  return (
                    <p className="df-output-note" key={`usage-${index}`}>
                      Attempt {index + 1} · {String(attempt.finish_reason || "unknown")}<br />
                      Input {measured(usage?.input_tokens)} · Cache read {measured(usage?.cache_read_input_tokens)} · Cache write {measured(usage?.cache_creation_input_tokens)}<br />
                      Total output {measured(attempt.response_token_count)} / {measured(attempt.max_tokens)} tokens · Visible {measured(attempt.response_char_count)} characters<br />
                      Thinking-token split unavailable · {String(attempt.effort || "effort not recorded")}
                    </p>
                  );
                })}
                {output ? (
                  <pre className="df-output-text">{output}</pre>
                ) : (
                  <p className="df-quiet">
                    {outputVisible
                      ? running
                        ? progress?.output_chars
                          ? "Response characters are arriving; no summary text has been provided."
                          : "Waiting for the provider’s first available output."
                        : "No provider transcript or journal draft was stored for this run."
                      : "PM output is not available at this event."}
                  </p>
                )}
              </>
            )}
            {tab === "book" && (
              <>
                <span className="df-eyebrow">
                  {showProposed
                    ? "Current → proposed"
                    : "Current book · reference"}
                </span>
                <h2>{usd(projection.equity, { compact: true })}</h2>
                <p className="df-output-note">{projection.reason}</p>
                <div className="df-allocation-list">
                  {projection.rows
                    .filter(
                      (r) =>
                        showProposed || r.current > 0 || r.ticker === "CASH",
                    )
                    .map((r) => (
                      <button
                        key={`${pid}:${r.ticker}:book`}
                        type="button"
                        onClick={() =>
                          r.ticker !== "CASH" && selectName(r.ticker)
                        }
                        disabled={r.ticker === "CASH"}
                      >
                        <span>{r.ticker}</span>
                        <b>
                          {projection.equity > 0
                            ? `${((100 * r.current) / projection.equity).toFixed(1)}%`
                            : "—"}
                        </b>
                        {showProposed && (
                          <strong
                            className={
                              Math.abs(r.proposed - r.current) > 0.01
                                ? "changed"
                                : ""
                            }
                          >
                            →{" "}
                            {projection.equity > 0
                              ? `${((100 * r.proposed) / projection.equity).toFixed(1)}%`
                              : "—"}
                          </strong>
                        )}
                      </button>
                    ))}
                </div>
              </>
            )}
          </div>
          <div className="df-inspector-foot">
            {tab === "output" && running && !followOutput && (
              <button
                className="df-follow-output"
                type="button"
                onClick={() => setFollowOutput(true)}
              >
                Follow output ↓
              </button>
            )}
            <span>
              {running
                ? "Analysis in progress · no approval available"
                : waiting
                  ? "Waiting for a new run"
                  : isComplete
                    ? packetStatus
                    : failed
                      ? "Run stopped · inspect the retained evidence"
                      : "Run data pending"}
            </span>
            {packet && !running && !failed ? (
              <a
                className="df-review-link"
                href={to.review(pid, undefined, mode)}
              >
                {readyCount
                  ? `Review ${readyCount} proposal${readyCount === 1 ? "" : "s"}`
                  : "Open Trade Review"}{" "}
                <b>→</b>
              </a>
            ) : !running && !waiting ? (
              <a className="df-secondary-link" href={to.commands(pid)}>
                Portfolio commands →
              </a>
            ) : null}
          </div>
        </aside>
      </div>
      <footer className={`df-timeline ${eventLogOpen ? "log-open" : ""}`}>
        <div className="df-timeline-toolbar">
          <div className="df-phase-track" aria-label="Analysis stages">
            {steps.map(([id, label], i) => {
              const target = events.findIndex((e) => e.phase === id);
              return (
                <button
                  type="button"
                  key={id}
                  disabled={target < 0}
                  aria-pressed={visualPhase === id}
                  className={target >= 0 && steps.findIndex(([phase]) => phase === visualPhase) > i ? "is-past" : ""}
                  onClick={() => selectEvent(target)}
                >
                  <span>{String(i + 1).padStart(2, "0")}</span>
                  {label}
                </button>
              );
            })}
          </div>
          <div className="df-timeline-actions">
            <button type="button" aria-expanded={eventLogOpen} aria-controls={`df-events-${pid}`} onClick={() => setEventLogOpen(!eventLogOpen)}>
              {eventLogOpen ? "Close log −" : "Event log +"}
            </button>
            {!running && events.length > 1 && (
              <button
                type="button"
                onClick={() => {
                  if (replaying) {
                    setReplaying(false);
                    attention.stop();
                  } else {
                    setCursor(0);
                    setReplaying(true);
                  }
                }}
              >
                {replaying ? "Pause replay" : "Replay events"}
              </button>
            )}
            {!atFrontier && (
              <button
                type="button"
                className="df-return"
                onClick={() => {
                  setCursor(null);
                  setReplaying(false);
                  attention.stop();
                }}
              >
                {running ? "Return to live" : "Latest event"} →
              </button>
            )}
            <span className="df-event-count">
              {Math.max(0, index + 1)} / {events.length} events
            </span>
          </div>
        </div>
        <div id={`df-events-${pid}`} hidden={!eventLogOpen}>
          {eventLogOpen && (
            events.length ? (
              <EventRail events={events} index={index} onSelect={selectEvent} />
            ) : (
              <div className="df-no-events">
                {waiting ? "Awaiting first event" : "No events available"}
              </div>
            )
          )}
          <div className="df-timeline-caption">
            <span>
              {progress?.stages?.length
                ? "Backend stage timestamps"
                : "Recorded trace step completion times"}
              {replaying ? " · paced replay" : ""}
            </span>
            <span>
              {running && progress?.elapsed_ms !== undefined
                ? `Last backend update at ${mss(progress.elapsed_ms / 1000)}`
                : trace?.trace_id
                  ? `Trace ${trace.trace_id}`
                  : ""}
            </span>
          </div>
        </div>
      </footer>
      <span
        className="df-motion-token"
        style={{ "--receipt-pulse": receipt.pulse } as CSSProperties}
        aria-hidden="true"
      />
    </main>
  );
}
