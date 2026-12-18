import { useDnaHistoryController, type HistoryLoad, type RestoreOutcome } from "../lib/hooks";
import type { DnaHistoryEntry } from "../lib/types";
import {
  SHOWN_AT_FIRST,
  currentVersion,
  firstLine,
  historyDate,
  isCurrent,
  restoreDiff,
  sourceLabel,
  textChanges,
} from "./dnaHistory";

export interface DnaHistoryViewProps {
  load: HistoryLoad;
  config: Record<string, unknown> | undefined;
  /** Unsaved Settings edits: restoring underneath them would be confusing. */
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

function outcomeText(outcome: RestoreOutcome): string {
  return `Restored version ${outcome.version}.` + (outcome.rescan ? " The watchlist is rescanning in the background." : "");
}

/** Desk Settings, Mandate section, under the Strategy DNA field. */
export function DnaHistoryView(props: DnaHistoryViewProps) {
  const { load, config, blocked, outcome } = props;
  return (
    <div className="dna-history">
      <span className="dna-history-title">DNA history</span>
      <p>
        Every change to the Strategy DNA, or to the settings that come from it, is kept as a version.
        Restoring one puts back its text and those settings.
      </p>
      {blocked && load.status === "ready" && load.entries.length > 0 ? (
        <p className="dna-history-note">Save or undo your unsaved changes before restoring a version.</p>
      ) : null}
      {outcome ? (
        <div className="dna-history-done" role="status">
          <p>{outcomeText(outcome)}</p>
          {outcome.historyError ? (
            <p className="dna-history-warn">
              The DNA and settings were restored, but this change was not added to the history: {outcome.historyError}
            </p>
          ) : null}
        </div>
      ) : null}
      {load.status === "loading" ? (
        <p>Loading DNA history…</p>
      ) : load.status === "error" ? (
        <div className="dna-history-error" role="alert">
          <b>DNA history unavailable</b>
          <p>{load.message}</p>
          <button type="button" onClick={props.onRetry}>Retry</button>
        </div>
      ) : load.entries.length === 0 ? (
        <p>
          No versions yet. The first time the DNA or its settings are saved, the version before the change
          is kept too, so it can be restored.
        </p>
      ) : (
        <HistoryList {...props} entries={load.entries} current={currentVersion(load.entries, config)} />
      )}
    </div>
  );
}

function HistoryList({
  entries,
  current,
  config,
  blocked,
  confirming,
  showAll,
  pending,
  error,
  onAsk,
  onCancel,
  onRestore,
  onShowAll,
}: DnaHistoryViewProps & { entries: DnaHistoryEntry[]; current: number | null }) {
  const visible = showAll ? entries : entries.slice(0, SHOWN_AT_FIRST);
  return (
    <>
      <ol className="dna-history-list">
        {visible.map((entry) => {
          const isTheCurrent = entry.version === current;
          const sameAsCurrent = !isTheCurrent && isCurrent(entry, config);
          const open = confirming === entry.version;
          return (
            <li key={entry.version}>
              <div className="dna-history-row">
                <div className="dna-history-meta">
                  <b>Version {entry.version}</b>
                  <span>{historyDate(entry.changed_at)}</span>
                  <span>{sourceLabel(entry)}</span>
                </div>
                <div className="dna-history-side">
                  {isTheCurrent ? (
                    <span className="dna-history-current">Current</span>
                  ) : sameAsCurrent ? (
                    <span className="dna-history-current">Same as current</span>
                  ) : open ? null : (
                    <button type="button" disabled={blocked || pending} onClick={() => onAsk(entry.version)}>
                      Restore this version
                    </button>
                  )}
                </div>
              </div>
              <p className="dna-history-line">{firstLine(entry.dna)}</p>
              {open ? (
                <RestoreConfirm
                  entry={entry}
                  config={config}
                  pending={pending}
                  error={error}
                  blocked={blocked}
                  onCancel={onCancel}
                  onRestore={onRestore}
                />
              ) : null}
            </li>
          );
        })}
      </ol>
      {entries.length > SHOWN_AT_FIRST ? (
        <button type="button" className="dna-history-more" onClick={() => onShowAll(!showAll)}>
          {showAll ? "Show the latest five" : `Show all ${entries.length} versions`}
        </button>
      ) : null}
    </>
  );
}

export function RestoreConfirm({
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
  const diff = restoreDiff(entry, config);
  return (
    <div className="dna-history-confirm">
      <b>Restore version {entry.version}?</b>
      <p>{textChanges(entry, config) ? "The Strategy DNA goes back to this text:" : "The Strategy DNA text is the same as now:"}</p>
      <pre className="dna-history-text">{entry.dna || "No text"}</pre>
      {diff.length ? (
        <>
          <p>These settings change with it:</p>
          <ul>
            {diff.map((line) => (
              <li key={line.label}>
                <b>{line.label}</b> {line.now} → {line.restored}
              </li>
            ))}
          </ul>
        </>
      ) : (
        <p>No settings change with it.</p>
      )}
      <p>
        The restore is saved as a new version, so it can be undone here. This also starts a rescan of the
        watchlist.
      </p>
      {error ? (
        <div className="dna-history-error" role="alert">
          <b>The server rejected this restore</b>
          <p>{error}</p>
        </div>
      ) : null}
      <div className="dna-history-actions">
        <button type="button" disabled={pending} onClick={onCancel}>Cancel</button>
        <button type="button" className="go" disabled={pending || blocked} onClick={() => onRestore(entry)}>
          {pending ? "Restoring…" : `Restore version ${entry.version}`}
        </button>
      </div>
    </div>
  );
}

export default function DnaHistoryPanel({
  pid,
  config,
  blocked,
}: {
  pid: string;
  config: Record<string, unknown> | undefined;
  blocked: boolean;
}) {
  const h = useDnaHistoryController(pid);
  return (
    <DnaHistoryView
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
