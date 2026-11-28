// The desk's mission in the new view, at the top of the Book tab. Same words as
// Classic (lib/mission); headings and buttons in this view's title case.
import { useState } from "react";
import { useMission, useMissionRestart } from "../../lib/hooks";
import { missionForDesk, type MissionBar } from "../../lib/mission";

function Progress({ bar }: { bar: MissionBar }) {
  const lo = bar.equityAt == null ? bar.startAt : Math.min(bar.startAt, bar.equityAt);
  const hi = bar.equityAt == null ? bar.startAt : Math.max(bar.startAt, bar.equityAt);
  return (
    <div className="lm-mission-bar" aria-hidden="true">
      <div className="track">
        <i className={`fill ${bar.direction}`} style={{ left: `${lo}%`, width: `${hi - lo}%` }} />
        <i className="start" style={{ left: `${bar.startAt}%` }} />
        {bar.equityAt != null ? <i className={`now ${bar.direction}`} style={{ left: `${bar.equityAt}%` }} /> : null}
      </div>
      <div className="scale">
        <span style={{ left: 0 }}>Floor</span>
        <span style={{ left: `${bar.startAt}%` }} className="mid">Start</span>
        <span style={{ right: 0 }}>Target</span>
      </div>
    </div>
  );
}

export default function MissionPanel({ pid, config }: { pid: string; config?: Record<string, unknown> }) {
  const query = useMission(pid);
  const restart = useMissionRestart(pid);
  const [confirming, setConfirming] = useState(false);
  const m = missionForDesk(query.data, query.isError, config);
  if (!m) return null;
  return (
    <div className={`lm-mission ${m.status}`} aria-label="Mission">
      <h3>
        {m.title ? `Mission, ${m.title} ` : null}
        <span className={m.title ? "hl" : "hl solo"}>{m.headline}</span>
      </h3>
      {m.bar ? <Progress bar={m.bar} /> : null}
      {m.facts.length ? (
        <div className="lm-stats">
          {m.facts.map((f) => (
            <div key={f.label}>
              <b>{f.value}</b>
              <span>{f.label}</span>
            </div>
          ))}
        </div>
      ) : null}
      <p className="lm-lead">{m.note}</p>
      {m.detail ? <p className="lm-lead detail">{m.detail}</p> : null}
      {m.canRestart ? (
        confirming ? (
          <>
            <p className="lm-lead strong">{m.restartPrompt}</p>
            {restart.isError ? (
              <p className="lm-warn" role="alert">
                <b>Mission Was Not Restarted</b> {(restart.error as Error).message}
              </p>
            ) : null}
            <div className="lm-acts">
              <button type="button" className="lm-btn" disabled={restart.isPending} onClick={() => { restart.reset(); setConfirming(false); }}>
                Cancel
              </button>
              <button type="button" className="lm-btn pri" disabled={restart.isPending} onClick={() => restart.mutate(undefined, { onSuccess: () => setConfirming(false) })}>
                {restart.isPending ? "Restarting…" : "Start The New Sprint"}
              </button>
            </div>
          </>
        ) : (
          <div className="lm-acts">
            <button type="button" className="lm-btn" onClick={() => setConfirming(true)}>Restart Mission…</button>
          </div>
        )
      ) : null}
      {m.history.length ? (
        <details className="lm-mission-hist">
          <summary>Past Sprints ({m.history.length})</summary>
          <ul className="lm-ul">{m.history.map((h) => <li key={h.key}>{h.text}</li>)}</ul>
        </details>
      ) : null}
    </div>
  );
}

/** One line in the desk's left summary, above the fold: the sprint and where it stands. */
export function MissionLine({ pid, config }: { pid: string; config?: Record<string, unknown> }) {
  const query = useMission(pid);
  const m = missionForDesk(query.data, query.isError, config);
  if (!m) return null;
  return (
    <div className={`lm-mission-line ${m.status}`}>
      {m.title ? `${m.title}: ` : ""}
      {m.headline}
    </div>
  );
}

