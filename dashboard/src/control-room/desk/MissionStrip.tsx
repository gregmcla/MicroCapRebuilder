/** The desk's mission on the Classic desk page: sprint, progress from floor
 *  through start to target, history, and Restart when the mission has failed.
 *  Words come from lib/mission (shared with the new view's MissionPanel). */

import { useState } from "react";
import { useMission, useMissionRestart } from "../lib/hooks";
import { missionForDesk, type MissionBar } from "../lib/mission";

function Progress({ bar }: { bar: MissionBar }) {
  const lo = bar.equityAt == null ? bar.startAt : Math.min(bar.startAt, bar.equityAt);
  const hi = bar.equityAt == null ? bar.startAt : Math.max(bar.startAt, bar.equityAt);
  return (
    <div className="mission-bar" aria-hidden="true">
      <div className="mission-track">
        <i className={`mission-fill ${bar.direction}`} style={{ left: `${lo}%`, width: `${hi - lo}%` }} />
        <i className="mission-tick start" style={{ left: `${bar.startAt}%` }} />
        {bar.equityAt != null ? <i className={`mission-now ${bar.direction}`} style={{ left: `${bar.equityAt}%` }} /> : null}
      </div>
      <div className="mission-scale">
        <span style={{ left: 0 }}>Floor</span>
        <span style={{ left: `${bar.startAt}%` }} className="mid">Start</span>
        <span style={{ right: 0 }} className="end">Target</span>
      </div>
    </div>
  );
}

export default function MissionStrip({ pid, config }: { pid: string; config?: Record<string, unknown> }) {
  const query = useMission(pid);
  const restart = useMissionRestart(pid);
  const [confirming, setConfirming] = useState(false);
  const m = missionForDesk(query.data, query.isError, config);
  if (!m) return null;
  return (
    <section className={`mission-strip ${m.status}`} aria-label="Mission">
      <div className="mission-head">
        {m.title ? (
          <>
            <span className="microlabel">Mission</span>
            <b>{m.title}</b>
          </>
        ) : null}
        <span className="mission-headline">{m.headline}</span>
      </div>
      {m.bar ? <Progress bar={m.bar} /> : null}
      {m.facts.length ? (
        <dl className="mission-facts">
          {m.facts.map((f) => (
            <div key={f.label}>
              <dt>{f.label}</dt>
              <dd>{f.value}</dd>
            </div>
          ))}
        </dl>
      ) : null}
      <p className="mission-note">{m.note}</p>
      {m.detail ? <p className="mission-detail">{m.detail}</p> : null}
      {m.canRestart ? (
        <div className="mission-restart">
          {confirming ? (
            <>
              <p>{m.restartPrompt}</p>
              {restart.isError ? <p className="mission-error" role="alert">Not restarted: {(restart.error as Error).message}</p> : null}
              <button type="button" className="go" disabled={restart.isPending} onClick={() => restart.mutate(undefined, { onSuccess: () => setConfirming(false) })}>
                {restart.isPending ? "Restarting…" : "Start the new sprint"}
              </button>
              <button type="button" disabled={restart.isPending} onClick={() => { restart.reset(); setConfirming(false); }}>
                Cancel
              </button>
            </>
          ) : (
            <button type="button" className="go" onClick={() => setConfirming(true)}>Restart mission…</button>
          )}
        </div>
      ) : null}
      {m.history.length ? (
        <details className="quiet mission-history">
          <summary>Past sprints ({m.history.length})</summary>
          <ul>{m.history.map((h) => <li key={h.key}>{h.text}</li>)}</ul>
        </details>
      ) : null}
    </section>
  );
}
