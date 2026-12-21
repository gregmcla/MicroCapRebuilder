/** Journal reading pane — read-only, version-addressable, and source-attributed. */

import { useMemo } from "react";
import { useJournal } from "../lib/hooks";
import { journalHtml } from "../lib/journalHtml";
import { to } from "../router";
import { splitJournal } from "../phone/journalText";
import { ledgerCheckStatement } from "../lib/journalCheck";

type JournalVersion = Record<string, unknown>;

function versionContent(version: JournalVersion): string | null {
  for (const key of ["content", "draft", "journal", "text"]) {
    const value = version[key];
    if (typeof value === "string" && value.trim()) return value;
  }
  return null;
}

function versionId(version: JournalVersion, index: number): string {
  for (const key of ["ts", "timestamp", "trace_id"]) {
    const value = version[key];
    if (typeof value === "string" && value.trim()) return value;
  }
  return `version-${index + 1}`;
}

function metaString(version: JournalVersion | null, key: string): string | null {
  const value = version?.[key];
  return typeof value === "string" && value.trim() ? value : null;
}

export default function JournalPane({
  deskId,
  deskName,
  versionKey,
  phone = false,
}: {
  deskId: string;
  deskName: string;
  versionKey?: string | null;
  phone?: boolean;
}) {
  const { data: journal, isLoading, isError, error, refetch } = useJournal(deskId);
  const versions = useMemo(
    () =>
      (journal?.versions ?? [])
        .map((version, index) => ({
          raw: version as JournalVersion,
          content: versionContent(version as JournalVersion),
          id: versionId(version as JournalVersion, index),
        }))
        .filter((version) => version.content != null),
    [journal],
  );
  const selectedIndex = versionKey
    ? versions.findIndex((version) => version.id === versionKey)
    : -1;
  const selected = selectedIndex >= 0 ? versions[selectedIndex] : null;
  const invalidVersion = !!versionKey && !selected;
  const text = selected?.content ?? journal?.content ?? "";
  const html = useMemo(() => journalHtml(text), [text]);
  const parts = useMemo(() => (phone ? splitJournal(text) : null), [phone, text]);
  const totalSessions = Math.max(journal?.total_versions ?? versions.length, versions.length);
  const sessionNo = selected ? selectedIndex + 1 : totalSessions;
  const metaVersion = selected?.raw ?? versions.at(-1)?.raw ?? null;
  const source = metaString(metaVersion, "source");
  const timestamp = metaString(metaVersion, "ts") ?? metaString(metaVersion, "timestamp");
  const traceId = metaString(metaVersion, "trace_id");
  const outcome = metaString(metaVersion, "outcome");
  // Only a loaded, valid entry that carries a real reconciliation result gets a "checked" line.
  const ledgerCheck = isLoading || isError || invalidVersion ? null : ledgerCheckStatement(metaVersion);
  const olderIndex = selected
    ? selectedIndex - 1
    : versions.length >= 2
      ? versions.length - 2
      : -1;
  const newerIndex = selected ? selectedIndex + 1 : -1;

  if (phone && parts) {
    const latest = selected ? to.journal(deskId, selected.id) : to.journal(deskId);
    return (
      <article className="phone-journal" aria-label={`${deskName} journal`}>
        <h2 className="phone-deskname">Journal</h2>
        {isLoading ? null : (
          <p className="phone-meta">
            Session {sessionNo || "—"}
            {timestamp ? ` · ${timestamp.replace("T", " ").slice(0, 16)}` : ""}
            {outcome ? ` · ${outcome.toLowerCase().replace(/_/g, " ")}` : ""}
            {ledgerCheck ? ` · ${ledgerCheck.toLowerCase()}` : ""}
          </p>
        )}
        {isLoading ? (
          <p className="phone-summary">Loading the journal…</p>
        ) : isError ? (
          <div className="journal-error">
            <b>Journal unavailable</b>
            <p>{error instanceof Error ? error.message : "Unknown source error"}</p>
            <button type="button" onClick={() => refetch()}>Retry</button>
          </div>
        ) : invalidVersion ? (
          <div className="journal-error">
            <b>Journal version not found</b>
            <a href={to.journal(deskId)}>Open latest</a>
          </div>
        ) : parts.prose ? (
          <div className="prose phone-prose" dangerouslySetInnerHTML={{ __html: journalHtml(parts.prose) }} />
        ) : (
          <p className="phone-summary">No journal yet. The PM writes the first entry at its first cycle.</p>
        )}
        <details className="phone-fold">
          <summary>Ledger record and trace</summary>
          {parts.ledger ? <div className="prose" dangerouslySetInnerHTML={{ __html: journalHtml(parts.ledger) }} /> : null}
          {traceId ? (
            <a className="phone-link" href={to.intelligence(deskId, "record", { trace: traceId })}>
              Decision trace<i>›</i>
            </a>
          ) : null}
          <a className="phone-link" href={latest}>
            Link to this session<i>›</i>
          </a>
        </details>
        <nav className="phone-pager" aria-label="Journal sessions">
          {olderIndex >= 0 ? (
            <a href={to.journal(deskId, versions[olderIndex].id)}>‹ Session {sessionNo - 1}</a>
          ) : (
            <span />
          )}
          <span>
            {sessionNo} of {totalSessions}
          </span>
          {selected ? (
            newerIndex < versions.length ? (
              <a href={to.journal(deskId, versions[newerIndex].id)}>Session {sessionNo + 1} ›</a>
            ) : (
              <a href={to.journal(deskId)}>Latest ›</a>
            )
          ) : (
            <span />
          )}
        </nav>
      </article>
    );
  }

  return (
    <aside className="dock reading" aria-label={`Reading pane — ${deskName} journal`}>
      <div className="rdhead">
        <h2>
          {deskName} — Journal{isLoading ? "" : `, session ${sessionNo || "—"}`}
        </h2>
        {ledgerCheck ? <span className="verify">{ledgerCheck}</span> : null}
        {isLoading ? null : (
          <span className="mono">
            {source ? `source ${source}` : "source unavailable"}
            {timestamp ? ` · ${timestamp.replace("T", " ")}` : ""}
            {outcome ? ` · ${outcome}` : ""}
          </span>
        )}
        {traceId ? (
          <a className="journal-trace" href={to.intelligence(deskId, "record", { trace: traceId })}>
            Decision trace · {traceId}
          </a>
        ) : null}
        <a className="close" href={to.desk(deskId)}>
          Back to dock (Esc)
        </a>
      </div>
      <div className="journal-legend" aria-label="Journal provenance legend">
        <span><i className="pm" />PM-authored prose</span>
        <span><i className="stamp" />Machine stamp</span>
        <span><i className="execution" />Execution record</span>
        <a href={selected ? to.journal(deskId, selected.id) : to.journal(deskId)}>
          {selected ? "Version deep link" : "Latest deep link"}
        </a>
      </div>
      <div className="rdbody">
        <div className="prose">
          {isLoading ? (
            <p style={{ color: "var(--ink-3)" }}>Loading the journal…</p>
          ) : isError ? (
            <div className="journal-error">
              <b>Journal unavailable</b>
              <p>{error instanceof Error ? error.message : "Unknown source error"}</p>
              <button type="button" onClick={() => refetch()}>Retry</button>
            </div>
          ) : invalidVersion ? (
            <div className="journal-error">
              <b>Journal version not found</b>
              <p>The requested version identifier is not in the current append-only history.</p>
              <a href={to.journal(deskId)}>Open latest</a>
            </div>
          ) : html ? (
            <span dangerouslySetInnerHTML={{ __html: html }} />
          ) : (
            <p style={{ color: "var(--ink-3)" }}>
              No journal yet — the PM writes entry #1 at its first cycle.
            </p>
          )}
        </div>
      </div>
      <div className="rdscrub">
        {olderIndex >= 0 ? (
          <a className="navbtn" href={to.journal(deskId, versions[olderIndex].id)}>← Older</a>
        ) : (
          <span className="navbtn disabled">← Older</span>
        )}
        <span className="sessions" aria-label={`${totalSessions} sessions`}>
          {versions.slice(-60).map((version, index) => (
            <a
              key={version.id}
              className={
                selected?.id === version.id ||
                (!selected && index === versions.slice(-60).length - 1)
                  ? "cur"
                  : ""
              }
              href={to.journal(deskId, version.id)}
              aria-label={`Open journal version ${version.id}`}
              title={version.id}
            />
          ))}
        </span>
        {selected ? (
          newerIndex < versions.length ? (
            <a className="navbtn" href={to.journal(deskId, versions[newerIndex].id)}>Newer →</a>
          ) : (
            <a className="navbtn" href={to.journal(deskId)}>Latest</a>
          )
        ) : (
          <span className="navbtn disabled">Latest</span>
        )}
      </div>
    </aside>
  );
}
