import { useMemo, useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { crApi } from "../lib/api";
import {
  useDeskState,
  useFleetHealth,
  useMarketView,
  useOperatorHealth,
  useSystemEvents,
  useSystemLogs,
} from "../lib/hooks";
import { to } from "../router";
import ContextDrawer from "../shell/ContextDrawer";
import {
  eventRows,
  filterOperations,
  marketViewHeadline,
  marketViewHealth,
  pipelineRows,
  scopedMarketViews,
  transactionRows,
  type OperationsStream,
} from "./derive";

const STREAMS: OperationsStream[] = [
  "ALL", "TRADES", "ANALYZE", "EXECUTE", "SCAN", "BOOKS", "MAINT", "WARNINGS",
];

function SourceError({ label, retry }: { label: string; retry: () => void }) {
  return (
    <div className="ops-source-error">
      <b>{label} unavailable</b>
      <button type="button" onClick={retry}>Retry</button>
    </div>
  );
}

export default function OperationsLedger({ pid }: { pid: string | null }) {
  const [stream, setStream] = useState<OperationsStream>("ALL");
  const events = useSystemEvents();
  const logs = useSystemLogs();
  const operator = useOperatorHealth();
  const fleet = useFleetHealth();
  const market = useMarketView();
  const marketViews = scopedMarketViews(market.data, pid);
  const marketUnknown = marketViews.filter((v) => v.status !== "OK").length;
  // Unknown benchmarks first: the line is cut to one row like its neighbours.
  const marketDetail = marketViews.length
    ? [...marketViews]
        .sort((a, b) => Number(a.status === "OK") - Number(b.status === "OK"))
        .map((v) => `${v.symbol}: ${marketViews.length > 1 ? `${marketViewHeadline(v)}, ` : ""}${marketViewHealth(v)}`)
        .join(" · ")
    : market.data ? "no active desk benchmark" : "market view source missing";
  const state = useDeskState(pid);
  const narrative = useQuery({
    queryKey: ["cr", "operational-narrative"],
    queryFn: () => crApi.systemNarrative(),
    enabled: false,
    retry: false,
    meta: { silentError: true },
  });
  const rows = useMemo(
    () =>
      filterOperations(
        [
          ...eventRows(events.data ?? []),
          ...(pid && state.data ? transactionRows(state.data.transactions, pid) : []),
          ...(!pid ? pipelineRows(logs.data?.days ?? []) : []),
        ],
        stream,
        pid,
      ),
    [events.data, logs.data?.days, pid, state.data, stream],
  );
  const scopeHealth = pid
    ? fleet.data?.desks.find((desk) => desk.portfolio_id === pid)
    : null;

  return (
    <ContextDrawer
      eyebrow={pid ? "Portfolio operations" : "Fleet operations"}
      title="Operations Ledger"
      meta={pid ? `Scope · ${pid}` : "Scope · fleet"}
      backHref={pid ? to.desk(pid) : to.fleet}
      wide
      className="operations-drawer"
    >
      <div className="operations-view">
        <section className="ops-commandbar">
          <div>
            <span className="microlabel">Scope</span>
            <a className={!pid ? "on" : ""} href={to.operations()}>Fleet</a>
            {pid ? <a className="on" href={to.operations(pid)}>{pid}</a> : null}
          </div>
          <div className="ops-streams" aria-label="Operations stream">
            {STREAMS.map((item) => (
              <button key={item} type="button" className={stream === item ? "on" : ""} onClick={() => setStream(item)}>{item}</button>
            ))}
          </div>
        </section>

        <section className="ops-health">
          <article className={operator.data?.needs_attention ? "warn" : "ok"}>
            <span className="microlabel">Operator</span>
            <b>{operator.data?.needs_attention ? "ATTENTION" : operator.data ? "HEALTHY" : "UNAVAILABLE"}</b>
            <small>{operator.data?.maintenance.finished_at?.replace("T", " ") ?? "no maintenance completion supplied"}</small>
          </article>
          <article className={(scopeHealth?.degraded ?? fleet.data?.degraded_count) ? "warn" : "ok"}>
            <span className="microlabel">Scan contract</span>
            <b>{scopeHealth ? scopeHealth.status.toUpperCase() : fleet.data ? `${fleet.data.desks.length - fleet.data.degraded_count}/${fleet.data.desks.length} HEALTHY` : "UNAVAILABLE"}</b>
            <small>{scopeHealth?.coverage_pct == null ? `${fleet.data?.degraded_count ?? "—"} degraded` : `${(scopeHealth.coverage_pct * 100).toFixed(1)}% real-bar coverage`}</small>
          </article>
          <article className={operator.data?.market_data.needs_attention ? "warn" : "ok"}>
            <span className="microlabel">Market data</span>
            <b>{operator.data?.market_data.status.toUpperCase() ?? "UNAVAILABLE"}</b>
            <small>{operator.data?.market_data.reason ?? "ingest health source missing"}</small>
          </article>
          <article className={marketUnknown ? "warn" : "ok"}>
            <span className="microlabel">Market view</span>
            <b>
              {!market.data
                ? "UNAVAILABLE"
                : marketViews.length === 1
                  ? marketViewHeadline(marketViews[0])
                  : `${marketViews.length - marketUnknown}/${marketViews.length} KNOWN`}
            </b>
            <small title={marketDetail}>{marketDetail}</small>
          </article>
          <article className={(operator.data?.journal_finalizations.pending ?? 0) > 0 ? "warn" : "ok"}>
            <span className="microlabel">Working memory</span>
            <b>{operator.data ? `${operator.data.journal_finalizations.pending} PENDING` : "UNAVAILABLE"}</b>
            <small>{operator.data ? `${operator.data.journal_finalizations.degraded} degraded finalizations` : "journal health source missing"}</small>
          </article>
          <article>
            <span className="microlabel">Visible rows</span>
            <b>{rows.length}</b>
            <small>{stream.toLowerCase()} · {pid ?? "fleet"}</small>
          </article>
        </section>

        {events.isError ? <SourceError label="Event ledger" retry={() => void events.refetch()} /> : null}
        {logs.isError && !pid ? <SourceError label="Pipeline log" retry={() => void logs.refetch()} /> : null}
        {operator.isError ? <SourceError label="Operator health" retry={() => void operator.refetch()} /> : null}
        {fleet.isError ? <SourceError label="Fleet scan health" retry={() => void fleet.refetch()} /> : null}
        {market.isError ? <SourceError label="Market view" retry={() => void market.refetch()} /> : null}
        {state.isError && pid ? <SourceError label="Transaction ledger" retry={() => void state.refetch()} /> : null}

        <section className="ops-grid">
          <article className="intel-panel ops-ledger">
            <header><span className="microlabel">Chronological evidence</span><span>NEWEST FIRST</span></header>
            <div className="ops-row-head"><span>Time</span><span>Stream</span><span>Scope</span><span>Record</span><span>Source</span></div>
            <div className="ops-rows">
              {rows.length ? rows.map((row) => (
                <details key={row.id}>
                  <summary>
                    <time>{row.ts.replace("T", " ").slice(0, 19)}</time>
                    <span className={`ops-kind ${row.level}`}>{row.stream}</span>
                    <span>{row.portfolioId ?? "fleet"}</span>
                    <b>{row.headline}</b>
                    <small>{row.source}</small>
                  </summary>
                  <div>
                    <p>{row.detail}</p>
                    {row.ticker ? <a href={to.position(row.portfolioId ?? pid ?? "", row.ticker)}>Position · {row.ticker}</a> : null}
                    {row.traceId && row.portfolioId ? <a href={to.intelligence(row.portfolioId, "record", { ticker: row.ticker, trace: row.traceId })}>Decision trace · {row.traceId}</a> : null}
                    {Object.keys(row.meta).length ? <pre>{JSON.stringify(row.meta, null, 2)}</pre> : null}
                  </div>
                </details>
              )) : <div className="intel-empty">No records match this scope and stream.</div>}
            </div>
          </article>

          <aside>
            <article className="intel-panel ops-briefing">
              <header><span className="microlabel">Operational briefing</span><span>ON DEMAND</span></header>
              {narrative.data?.narrative ? (
                <>
                  <p>{narrative.data.narrative}</p>
                  <small>{narrative.data.generated_at.replace("T", " ")} · {narrative.data.cached ? "cached" : "generated"}</small>
                </>
              ) : narrative.isError ? (
                <div className="intel-inline-error">Briefing unavailable. The underlying ledgers remain live.</div>
              ) : (
                <div className="ops-generate">
                  <p>Generation is never triggered by opening this read-only ledger.</p>
                  <button type="button" disabled={narrative.isFetching} onClick={() => void narrative.refetch()}>
                    {narrative.isFetching ? "Generating…" : "Generate briefing"}
                  </button>
                </div>
              )}
            </article>

            {!pid ? (
              <article className="intel-panel ops-pipeline">
                <header><span className="microlabel">Pipeline status</span><span>LAST 7 DAYS</span></header>
                {(logs.data?.days ?? []).slice(0, 7).map((day) => (
                  <div key={day.date}>
                    <span>{day.date}</span>
                    {Object.entries(day.pipeline).map(([key, job]) => (
                      <b key={key} className={job.status}>{key.replace("_", " ")} · {job.status === "missing" ? "—" : `${job.ok}/${job.ok + job.failed}`}</b>
                    ))}
                    <small>{day.watchdog_restarts} restarts</small>
                  </div>
                ))}
              </article>
            ) : (
              <article className="intel-panel ops-scan-detail">
                <header><span className="microlabel">Scan provenance</span><span>{scopeHealth?.status ?? "UNAVAILABLE"}</span></header>
                {scopeHealth ? (
                  <>
                    <b>{scopeHealth.bars_covered?.toLocaleString() ?? "—"} / {scopeHealth.universe?.toLocaleString() ?? "—"} real bars</b>
                    <span>{scopeHealth.board ?? "—"} active candidates</span>
                    <small>{scopeHealth.finished_at?.replace("T", " ") ?? "finish time unavailable"}</small>
                    {scopeHealth.reasons.map((reason) => <p key={reason}>{reason}</p>)}
                    {(scopeHealth.warnings ?? []).map((warning) => <p key={warning}>{warning}</p>)}
                  </>
                ) : <div className="intel-empty">No scan-health record for this scope.</div>}
              </article>
            )}
          </aside>
        </section>
      </div>
    </ContextDrawer>
  );
}
