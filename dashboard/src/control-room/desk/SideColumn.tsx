/** The right-hand column of a desk: what is closest to its stop and the PM's latest
 *  words, until a holding or a trade ticket takes its place. Nothing covers the table. */

import type { PortfolioState } from "../../lib/types";
import { stopDistance } from "../lib/derive";
import { useJournal } from "../lib/hooks";
import type { DecisionTraceSummaryLite, FactorEfficacyDoc } from "../lib/types";
import { firstProse } from "../phone/journalText";
import { to } from "../router";

export default function SideColumn({
  pid,
  state,
  efficacy,
  lastCycle,
}: {
  pid: string;
  state: PortfolioState;
  efficacy: FactorEfficacyDoc | undefined;
  lastCycle: DecisionTraceSummaryLite | undefined;
}) {
  const { data: journal } = useJournal(pid);
  const prose = typeof journal?.content === "string" ? firstProse(journal.content) : null;
  const near = state.positions
    .filter((p) => stopDistance(p) != null)
    .sort((a, b) => stopDistance(a)! - stopDistance(b)!)
    .slice(0, 5);
  const widest = Math.max(1, ...near.map((p) => stopDistance(p)!));
  const verdicts = efficacy?.factors
    ? Object.entries(efficacy.factors)
        .filter(([, v]) => v.verdict && v.verdict !== "UNKNOWN")
        .sort((a, b) => (a[1].verdict === "INVERTED" ? -1 : b[1].verdict === "INVERTED" ? 1 : (b[1].ic_mean || 0) - (a[1].ic_mean || 0)))
    : [];
  const notable = verdicts.filter(([, v]) => v.verdict !== "NEUTRAL").slice(0, 3);
  return (
    <>
      <section>
        <h3>Closest to Stop</h3>
        {near.length ? (
          near.map((p) => {
            const sd = stopDistance(p)!;
            return (
              <a key={p.ticker} className={`sline${sd < 3 ? " near" : ""}`} href={to.position(pid, p.ticker)} aria-label={`Inspect ${p.ticker}, ${sd.toFixed(1)} percent from stop`}>
                <span className="tk">{p.ticker}</span>
                <span className="track">
                  <i style={{ width: `${Math.max(0, (sd / widest) * 100).toFixed(0)}%` }} />
                </span>
                <span className="dv">{sd.toFixed(1)}%</span>
              </a>
            );
          })
        ) : (
          <p className="q">No stops set.</p>
        )}
      </section>
      <section>
        <h3>Latest From the PM</h3>
        {prose ? <p className="prose">{prose}</p> : <p className="q">Nothing written yet.</p>}
        <div className="linkrow">
          <a href={to.journal(pid)}>Read the Journal</a>
          <a href={to.intelligence(pid)}>Factor Verdicts</a>
        </div>
      </section>
      {notable.length ? (
        <details className="side-details">
          <summary>Factor Verdicts, {efficacy?.lookback_days ?? 45}d</summary>
          {notable.map(([k, v]) => (
            <div key={k} className="kvrow">
              <span>
                {k.replace(/_/g, " ").replace(/\b\w/g, (c) => c.toUpperCase())}, {(v.verdict ?? "").charAt(0)}
                {(v.verdict ?? "").slice(1).toLowerCase()}
              </span>
              <span className="mono">
                IC {(v.ic_mean ?? 0) > 0 ? "+" : "−"}
                {Math.abs(v.ic_mean ?? 0).toFixed(3)}
              </span>
            </div>
          ))}
          {verdicts.length > notable.length ? <div className="kvrow"><span>{verdicts.length - notable.length} others neutral</span></div> : null}
        </details>
      ) : null}
      {lastCycle ? (
        <details className="side-details">
          <summary>
            Last Cycle, <time>{(lastCycle.started_at ?? lastCycle.timestamp)?.slice(11, 16) ?? "—"}</time>
          </summary>
          <div className="kvrow">
            <span>Proposed → Approved</span>
            <span className="mono">
              {lastCycle.final_summary?.total_proposed ?? lastCycle.proposal_ids?.length ?? "—"} → {lastCycle.final_summary?.approved ?? lastCycle.approved ?? "—"}
            </span>
          </div>
          <div className="kvrow">
            <span>Vetoed by You</span>
            <span className="mono">{lastCycle.final_summary?.vetoed ?? lastCycle.vetoed ?? 0}</span>
          </div>
          <div className="kvrow">
            <span>Trace</span>
            <span className="mono">{lastCycle.trace_id?.slice(-13)}</span>
          </div>
        </details>
      ) : null}
    </>
  );
}
