// DNA history inside Settings, under the Strategy DNA. Same versions, checks and call as Classic.
import { useDnaHistoryController, type HistoryLoad, type RestoreOutcome } from "../../lib/hooks";
import type { DnaHistoryEntry } from "../../lib/types";
import {
  SHOWN_AT_FIRST,
  currentVersion,
  firstLine,
  historyDate,
  isCurrent,
  restoreDiff,
  sourceLabel,
  textChanges,
} from "../../settings/dnaHistory";

export interface DnaHistoryPaneViewProps {
  load: HistoryLoad;
  config: Record<string, unknown> | undefined;
  blocked: boolean;
  confirming: number | null;
  showAll: boolean;
  pending: boolean;
  error: string | null;
  outcome: RestoreOutcome | null;
  onAsk: (version: number) => void;
  onCancel: () => void;
  onRestore: (entry: DnaHistoryEntry) => void;
  onShowAll: (all: boolean) => void;
  onRetry: () => void;
}

export function DnaHistoryPaneView(props: DnaHistoryPaneViewProps) {
  const { load, config, blocked, confirming, showAll, pending, error, outcome } = props;
  const entries = load.status === "ready" ? load.entries : [];
  const current = currentVersion(entries, config);
  const visible = showAll ? entries : entries.slice(0, SHOWN_AT_FIRST);
  return (
    <div className="lm-sub lm-dnah">
      <h3>DNA History</h3>
      <p className="lm-lead">
        Every change to the Strategy DNA, or to the settings that come from it, is kept as a version. Restoring one puts back its text and those settings.
      </p>
      {blocked && entries.length > 0 ? <p className="lm-note">Save or undo your unsaved changes before restoring a version.</p> : null}
      {outcome ? (
        <p className="lm-saved" role="status">
          <b>Restored Version {outcome.version}</b>
          {outcome.rescan ? "The watchlist is rescanning in the background." : "Takes effect at the next Analyze."}
        </p>
      ) : null}
      {outcome?.historyError ? (
        <p className="lm-warn">
          <b>History Not Recorded</b>
          The DNA and settings were restored, but this change was not added to the history: {outcome.historyError}
        </p>
      ) : null}
      {load.status === "loading" ? (
        <p className="lm-empty">Loading DNA history…</p>
      ) : load.status === "error" ? (
        <>
          <p className="lm-warn" role="alert">
            <b>DNA History Unavailable</b>
            {load.message}
          </p>
          <button type="button" className="lm-btn sm" onClick={props.onRetry}>Retry</button>
        </>
      ) : entries.length === 0 ? (
        <p className="lm-lead">No versions yet. The first time the DNA or its settings are saved, the version before the change is kept too, so it can be restored.</p>
      ) : (
        <>
          <ol className="lm-dnah-list">
            {visible.map((entry) => {
              const isTheCurrent = entry.version === current;
              const same = !isTheCurrent && isCurrent(entry, config);
              const open = confirming === entry.version;
              return (
                <li key={entry.version}>
                  <div className="lm-dnah-row">
                    <div className="lm-dnah-meta">
                      <b>Version {entry.version}</b>
                      <span>{historyDate(entry.changed_at, { title: true })}</span>
                      <span>{sourceLabel(entry, { title: true })}</span>
                    </div>
                    {isTheCurrent ? (
                      <span className="lm-dnah-cur">Current</span>
                    ) : same ? (
                      <span className="lm-dnah-cur">Same As Current</span>
                    ) : open ? null : (
                      <button type="button" className="lm-btn sm" disabled={blocked || pending} onClick={() => props.onAsk(entry.version)}>
                        Restore This Version
                      </button>
                    )}
                  </div>
                  <p className="lm-dnah-line">{firstLine(entry.dna)}</p>
                  {open ? <Confirm entry={entry} config={config} pending={pending} error={error} blocked={blocked} onCancel={props.onCancel} onRestore={props.onRestore} /> : null}
                </li>
              );
            })}
          </ol>
          {entries.length > SHOWN_AT_FIRST ? (
            <button type="button" className="lm-btn sm lm-dnah-more" onClick={() => props.onShowAll(!showAll)}>
              {showAll ? "Show The Latest Five" : `Show All ${entries.length} Versions`}
            </button>
          ) : null}
        </>
      )}
    </div>
  );
}

function Confirm({
  entry,
  config,
  pending,
  error,
  blocked,
  onCancel,
  onRestore,
}: {
  entry: DnaHistoryEntry;
  config: Record<string, unknown> | undefined;
  pending: boolean;
  error: string | null;
  blocked: boolean;
  onCancel: () => void;
  onRestore: (entry: DnaHistoryEntry) => void;
}) {
  const diff = restoreDiff(entry, config, { title: true });
  return (
    <div className="lm-dnah-confirm">
      <b>Restore Version {entry.version}?</b>
      <p className="lm-lead">{textChanges(entry, config) ? "The Strategy DNA goes back to this text:" : "The Strategy DNA text is the same as now:"}</p>
      <div className="lm-dnah-text">{entry.dna || "No text"}</div>
      {diff.length ? (
        <>
          <p className="lm-lead">These settings change with it:</p>
          <ul className="lm-ul">
            {diff.map((line) => (
              <li key={line.label}>
                <b>{line.label}</b> {line.now} To {line.restored}
              </li>
            ))}
          </ul>
        </>
      ) : (
        <p className="lm-lead">No settings change with it.</p>
      )}
      <p className="lm-lead">The restore is saved as a new version, so it can be undone here. This also starts a rescan of the watchlist.</p>
      {error ? (
        <p className="lm-warn" role="alert">
          <b>The Server Rejected This Restore</b>
          {error}
        </p>
      ) : null}
      <div className="lm-acts">
        <button type="button" className="lm-btn" disabled={pending} onClick={onCancel}>Cancel</button>
        <button type="button" className="lm-btn pri" disabled={pending || blocked} onClick={() => onRestore(entry)}>
          {pending ? "Restoring…" : `Restore Version ${entry.version}`}
        </button>
      </div>
    </div>
  );
}

export default function DnaHistoryPane({ pid, config, blocked }: { pid: string; config: Record<string, unknown> | undefined; blocked: boolean }) {
  const h = useDnaHistoryController(pid);
  return (
    <DnaHistoryPaneView
      load={h.load}
      config={config}
      blocked={blocked}
      confirming={h.confirming}
      showAll={h.showAll}
      pending={h.pending}
      error={h.error}
      outcome={h.outcome}
      onAsk={h.ask}
      onCancel={h.cancel}
      onRestore={h.restore}
      onShowAll={h.setShowAll}
      onRetry={h.retry}
    />
  );
}
