// Journal tab: what the PM wrote, one session at a time. Read-only.
import { useMemo, useState } from "react";
import { useJournal } from "../../lib/hooks";
import { journalHtml } from "../../lib/journalHtml";
import { SourceError } from "./common";
import { dateTime } from "./text";

type Version = Record<string, unknown>;
const textOf = (v: Version): string | null => {
  for (const k of ["content", "draft", "journal", "text"]) {
    const x = v[k];
    if (typeof x === "string" && x.trim()) return x;
  }
  return null;
};
const stampOf = (v: Version | null): string | null => {
  for (const k of ["ts", "timestamp"]) {
    const x = v?.[k];
    if (typeof x === "string" && x.trim()) return x;
  }
  return null;
};

export default function JournalTab({ pid, name }: { pid: string; name: string }) {
  const q = useJournal(pid);
  const versions = useMemo(
    () => (q.data?.versions ?? []).map((v) => v as Version).filter((v) => textOf(v) != null),
    [q.data],
  );
  // back counts from the latest: 0 is the current journal.
  const [back, setBack] = useState(0);
  const idx = versions.length - 1 - back;
  const selected = back > 0 && idx >= 0 ? versions[idx] : null;
  const text = selected ? (textOf(selected) ?? "") : (q.data?.content ?? (versions.at(-1) ? textOf(versions.at(-1)!) : "") ?? "");
  const html = useMemo(() => journalHtml(text), [text]);
  const total = Math.max(q.data?.total_versions ?? versions.length, versions.length);
  const stamp = stampOf(selected ?? versions.at(-1) ?? null);
  return (
    <section className="lm-sec">
      <h2>Journal</h2>
      <p className="lm-lead">{name}, written by the PM</p>
      {q.isLoading ? (
        <p className="lm-empty">Loading the journal…</p>
      ) : q.isError ? (
        <SourceError title="Journal Unavailable" error={q.error} onRetry={() => q.refetch()} />
      ) : html ? (
        <>
          <div className="lm-jnav">
            <button type="button" className="lm-btn sm" disabled={back >= versions.length - 1} onClick={() => setBack(back + 1)}>
              Older
            </button>
            <span>
              {back === 0 ? "Latest, " : ""}
              {stamp ? `${dateTime(stamp)}. ` : ""}Entry {total - back} Of {total}
            </span>
            <button type="button" className="lm-btn sm" disabled={back === 0} onClick={() => setBack(back - 1)}>
              Newer
            </button>
          </div>
          <div className="lm-prose" dangerouslySetInnerHTML={{ __html: html }} />
        </>
      ) : (
        <p className="lm-empty">No journal yet. The PM writes the first entry at its first cycle.</p>
      )}
    </section>
  );
}
