/** The Analyze route owns freshness and packet identity. The Decision Field is
 * a read-only projection; it never launches, approves, or executes an action. */
import { useAnalyzeRun } from "./useAnalyzeRun";
import DecisionField from "./DecisionField";
import type { AnalysisMode } from "../router";

interface Props {
  pid: string;
  phase: string | null;
  mode: AnalysisMode;
  launchMs: number | null;
}

function ObservatoryRun({ pid, phase, mode, launchMs }: Props) {
  const run = useAnalyzeRun(pid, phase, mode, launchMs);
  const { overview, book, watchlist, scan } = run;
  return (
    <DecisionField
      key={run.progress?.started_at ?? run.traceId ?? "starting"}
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
      progress={run.progress}
      trace={run.trace}
      packet={run.packet}
      running={run.running}
      waiting={run.waiting}
      loading={run.loading}
      sealing={run.sealing}
      failed={run.failed}
      connectionError={run.connectionError}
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
