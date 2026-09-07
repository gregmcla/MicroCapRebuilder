/** The Analyze route owns freshness and packet identity. The Decision Field is
 * a read-only projection; it never launches, approves, or executes an action. */
import { useEffect, useRef } from "react";
import {
  useAnalyzeProgress,
  useDecisionTrace,
  useDecisionsRecent,
  useDeskState,
  useOverview,
  usePending,
  useWatchlist,
  useFleetHealth,
} from "../lib/hooks";
import { completedTrace, progressMatchesTrace } from "./fieldModel";
import { pendingPacketMatches, progressBelongsToLaunch } from "./runState";
import DecisionField from "./DecisionField";
import { to, type AnalysisMode } from "../router";

interface Props {
  pid: string;
  phase: string | null;
  mode: AnalysisMode;
  launchMs: number | null;
}

function ObservatoryRun({ pid, phase, mode, launchMs }: Props) {
  const overview = useOverview();
  const book = useDeskState(pid);
  const watchlist = useWatchlist(pid);
  const health = useFleetHealth();
  const refetchWatchlist = watchlist.refetch;
  const refreshedWatchlist = useRef<string | null>(null);
  const scan = health.data?.desks.find((desk) => desk.portfolio_id === pid);
  const pending = usePending(pid, mode);
  const refetchPending = pending.refetch;
  const recent = useDecisionsRecent(pid);
  const launching = phase === "launching" && launchMs !== null;
  const progress = useAnalyzeProgress(pid, true, mode, launching);
  const refreshEvent = progress.data?.stages?.find(
    (s) => s.name === "watchlist_refreshed",
  );
  const refreshKey = refreshEvent
    ? `${progress.data?.started_at}:${refreshEvent.at_ms}`
    : null;
  useEffect(() => {
    if (!refreshKey || refreshedWatchlist.current === refreshKey) return;
    refreshedWatchlist.current = refreshKey;
    void refetchWatchlist();
  }, [refreshKey, refetchWatchlist]);
  const current = progressBelongsToLaunch(progress.data?.started_at, launchMs);
  const running = current && progress.data?.status === "running";
  const failed = current && progress.data?.status === "failed";
  const waiting = launching && !current;
  const freshRoute = launching || phase === "running" || running;
  const doneId = current ? completedTrace(progress.data) : null;
  const slot = pending.data?.pending === false ? undefined : pending.data;
  const matches = pendingPacketMatches(slot, doneId, freshRoute);
  const lastCycle = recent.data?.find((c) => (c.mode || "full") === mode);
  const traceId =
    running || waiting || failed
      ? null
      : freshRoute
        ? doneId
        : (slot?.trace_id ?? doneId ?? lastCycle?.trace_id ?? null);
  const trace = useDecisionTrace(pid, traceId);
  const traceReady = !!traceId && trace.data?.trace_id === traceId;
  const packet =
    !running && !waiting && !failed && matches && slot?.trace_id === traceId
      ? slot
      : undefined;
  const progressForField =
    current &&
    (running ||
      failed ||
      freshRoute ||
      progressMatchesTrace(progress.data, traceId))
      ? progress.data
      : undefined;
  // Completion and the review packet are separate writes. Poll promptly across
  // that short boundary so the field cannot strand the operator on a stale
  // pre-run packet.
  useEffect(() => {
    if (!doneId || running || matches) return;
    void refetchPending();
    const timer = window.setInterval(() => void refetchPending(), 750);
    return () => window.clearInterval(timer);
  }, [doneId, running, matches, refetchPending]);

  // A newly launched Analyze run ends at Trade Review after briefly exposing
  // its final proposal paths. Recorded Observatory visits remain on the field.
  useEffect(() => {
    if (!freshRoute || !doneId || running || waiting || failed || !matches || !slot)
      return;
    const reduced = window.matchMedia("(prefers-reduced-motion: reduce)").matches;
    const timer = window.setTimeout(() => {
      window.location.hash = to.review(pid, undefined, mode).slice(1);
    }, reduced ? 600 : 2200);
    return () => window.clearTimeout(timer);
  }, [doneId, failed, freshRoute, matches, mode, pid, running, slot, waiting]);

  const error = book.error || progress.error || pending.error || trace.error;
  const connectionError =
    error instanceof Error ? error.message : error ? String(error) : null;
  const sealing =
    !waiting && !running && !failed && freshRoute && !packet && !traceReady;
  return (
    <DecisionField
      key={progressForField?.started_at ?? traceId ?? "starting"}
      pid={pid}
      name={overview.data?.portfolios?.find((p) => p.id === pid)?.name ?? pid}
      mode={mode}
      book={book.data}
      watchlist={watchlist.data}
      watchlistError={watchlist.error ? "Watchlist unavailable" : undefined}
      scanUniverse={scan?.universe}
      scanAt={scan?.finished_at}
      universeName={
        overview.data?.portfolios?.find((p) => p.id === pid)?.universe
      }
      progress={progressForField}
      trace={traceReady ? trace.data : undefined}
      packet={packet}
      running={running}
      waiting={waiting}
      loading={progress.isPending || (!running && !waiting && recent.isPending)}
      sealing={sealing || (!!traceId && trace.isPending && !packet)}
      failed={failed}
      connectionError={connectionError}
    />
  );
}

export default function ObservatoryView(props: Props) {
  return (
    <ObservatoryRun
      key={`${props.pid}:${props.mode}:${props.launchMs ?? "recorded"}`}
      {...props}
    />
  );
}
