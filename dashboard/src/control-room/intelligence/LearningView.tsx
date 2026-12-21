import { useMemo } from "react";
import { DNA_AXES, type BaseLineageEvent, type DnaAxis } from "../../lib/types";
import {
  useDeskState,
  useDnaProfile,
  useFactorEfficacy,
  useIntelligenceBrief,
  useLineage,
  useLineageSummary,
} from "../lib/hooks";
import { pct, sgn, usd } from "../lib/format";
import { to } from "../router";
import { labelize, lineageEventSummary, lineageStatusLabel, mergeFactorRows } from "./derive";
import LessonsPanel from "./LessonsPanel";

function eventTrace(event: BaseLineageEvent): string | null {
  for (const key of ["trace_id", "source_trace_id"]) {
    const value = event[key];
    if (typeof value === "string" && value) return value;
  }
  return null;
}

export default function LearningView({
  pid,
  ticker,
}: {
  pid: string;
  ticker?: string | null;
}) {
  const state = useDeskState(pid);
  const brief = useIntelligenceBrief(pid);
  const efficacy = useFactorEfficacy(pid);
  const dna = useDnaProfile(pid);
  const held = useMemo(
    () => (state.data?.positions ?? []).map((position) => position.ticker),
    [state.data?.positions],
  );
  const selectedTicker = ticker ?? held[0] ?? null;
  const lineage = useLineage(pid, selectedTicker);
  const lineageSummary = useLineageSummary(pid, selectedTicker);
  // Nothing to say about the factors until both sources have answered (or one has, with rows).
  const factorRows = mergeFactorRows(
    efficacy.data,
    brief.data?.factor_summary?.factors ?? [],
  );

  const factorsLoading = factorRows.length === 0 && (efficacy.isLoading || brief.isLoading);
  // With no ticker in the route, the first held position is the default; until the book has loaded there is none yet.
  const lineageWaitingOnBook = !ticker && state.isLoading;

  return (
    <div className="intel-view learning-view">
      <section className="intel-learning-grid">
        <article className="intel-panel factor-panel">
          <header>
            <span className="microlabel">Measured factor efficacy</span>
            <span>
              {efficacy.data
                ? `${efficacy.data.lookback_days ?? "—"}D · ${efficacy.data.benchmark ?? "benchmark unspecified"}`
                : efficacy.isLoading
                  ? "Reading efficacy…"
                  : "Source pending"}
            </span>
          </header>
          {efficacy.isError && !brief.data?.factor_summary ? (
            <div className="intel-inline-error">
              Efficacy source unavailable · <button type="button" onClick={() => efficacy.refetch()}>retry</button>
            </div>
          ) : factorsLoading ? (
            <div className="intel-inline-loading">Reading the factor record…</div>
          ) : (
            <>
              <div className="factor-head">
                <span>Factor</span><span>Verdict</span><span>IC mean</span><span>n</span><span>Win rate</span><span>P&L contribution</span>
              </div>
              {factorRows.length === 0 ? <div className="intel-empty">No factor learning yet.</div> : null}
              <div className="factor-rows">
                {factorRows.map((row) => (
                  <div key={row.key}>
                    <b>{row.label}</b>
                    <span className={`verdict ${row.verdict.toLowerCase()}`}>{row.verdict}</span>
                    <strong className={row.ic == null ? "" : sgn(row.ic)}>{row.ic == null ? "—" : row.ic.toFixed(3)}</strong>
                    <span>{row.n || "—"}</span>
                    <span>{row.winRate == null ? "—" : pct(row.winRate)}</span>
                    <span className={row.contribution == null ? "" : sgn(row.contribution)}>
                      {row.contribution == null ? "—" : usd(row.contribution, { sign: true })}
                    </span>
                  </div>
                ))}
              </div>
              <footer>
                <span>{efficacy.data?.generated_at ? `Measured ${efficacy.data.generated_at.replace("T", " ")}` : "No efficacy timestamp supplied"}</span>
                <span>
                  {brief.data
                    ? `${brief.data.factor_summary?.total_analyzed_trades ?? 0} closed trades in attribution source`
                    : brief.isLoading
                      ? "Reading the attribution source…"
                      : "Attribution source unavailable"}
                </span>
              </footer>
            </>
          )}
        </article>

        <article className="intel-panel dna-panel">
          <header><span className="microlabel">Strategy DNA</span><span>Stated vs observed</span></header>
          {dna.isError ? (
            <div className="intel-inline-error">
              DNA source unavailable · <button type="button" onClick={() => dna.refetch()}>retry</button>
            </div>
          ) : dna.data ? (
            <>
              <p className="intel-lede">{dna.data.drift_summary || "Stated and observed behavior are closely aligned."}</p>
              <div className="dna-axis-list">
                {DNA_AXES.map((axis: DnaAxis) => {
                  const stated = dna.data.stated[axis];
                  const measured = dna.data.measured[axis];
                  const drift = dna.data.drift[axis] ?? 0;
                  return (
                    <div key={axis}>
                      <span>{labelize(axis)}</span>
                      <div>
                        <i className="stated" style={{ width: `${stated}%` }} />
                        <i className="measured" style={{ width: `${measured}%` }} />
                      </div>
                      <b>{stated.toFixed(0)}</b>
                      <strong>{measured.toFixed(0)}</strong>
                      <small className={Math.abs(drift) >= 25 ? "material" : ""}>{drift > 0 ? "+" : ""}{drift.toFixed(0)}</small>
                    </div>
                  );
                })}
              </div>
              <footer>
                <span><i className="legend-stated" /> Stated</span>
                <span><i className="legend-measured" /> Observed</span>
                <span>{Math.round(dna.data.measured.confidence * 100)}% observed confidence</span>
              </footer>
            </>
          ) : <div className="intel-inline-loading">Reading DNA profile…</div>}
        </article>
      </section>

      <LessonsPanel pid={pid} />

      <section className="intel-panel lineage-panel">
        <header>
          <span className="microlabel">Position lineage</span>
          <span>{selectedTicker ? `${selectedTicker} · ${lineage.data?.events.length ?? "—"} events` : lineageWaitingOnBook ? "Reading the book…" : "No ticker"}</span>
        </header>
        <div className="lineage-layout">
          <nav aria-label="Choose position lineage">
            <span className="microlabel">Held positions</span>
            {held.map((item) => (
              <a
                key={item}
                className={item === selectedTicker ? "on" : ""}
                href={to.intelligence(pid, "learning", { ticker: item })}
              >
                {item}
              </a>
            ))}
            {selectedTicker && !held.includes(selectedTicker) ? <b>{selectedTicker} · closed</b> : null}
          </nav>
          <div className="lineage-record">
            {!selectedTicker && lineageWaitingOnBook ? (
              <div className="intel-inline-loading">Reading the book…</div>
            ) : !selectedTicker ? (
              <div className="intel-empty">No position is available for lineage inspection.</div>
            ) : lineage.isError ? (
              <div className="intel-inline-error">
                Lineage unavailable for {selectedTicker} · <button type="button" onClick={() => lineage.refetch()}>retry</button>
              </div>
            ) : lineage.isLoading ? (
              <div className="intel-inline-loading">Reading {selectedTicker} lineage…</div>
            ) : (
              <>
                <div className="lineage-summary">
                  <b>{selectedTicker}</b>
                  {lineageSummary.isLoading ? (
                    <span>Reading the summary…</span>
                  ) : (
                    <>
                      <span>{lineageStatusLabel(lineageSummary.data?.current_status)}</span>
                      <span>{lineageSummary.data?.first_seen ? `first seen ${lineageSummary.data.first_seen}` : "first seen unavailable"}</span>
                      <span>{lineageSummary.data ? `${lineageSummary.data.total_trades} closed · ${usd(lineageSummary.data.total_pnl, { sign: true })}` : "trade summary unavailable"}</span>
                    </>
                  )}
                </div>
                {lineage.data && lineage.data.events.length === 0 ? (
                  <div className="intel-empty">No lineage events are recorded for {selectedTicker}.</div>
                ) : null}
                <div className="lineage-events">
                  {(lineage.data?.events ?? []).map((event, index) => {
                    const trace = eventTrace(event);
                    return (
                      <article key={`${event.timestamp}:${event.kind}:${index}`}>
                        <time>{event.timestamp.replace("T", " ").slice(0, 19)}</time>
                        <i />
                        <div>
                          <b>{labelize(event.kind)}</b>
                          <span>{lineageEventSummary(event)}</span>
                          {trace ? <a href={to.intelligence(pid, "record", { ticker: selectedTicker, trace })}>Decision trace · {trace}</a> : null}
                        </div>
                      </article>
                    );
                  })}
                </div>
              </>
            )}
          </div>
        </div>
      </section>
    </div>
  );
}
