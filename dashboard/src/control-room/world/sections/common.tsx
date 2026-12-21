// Small pieces shared by the desk tabs and windows.
import type { ReactNode } from "react";

export function Stat({ value, label, tone }: { value: ReactNode; label: string; tone?: string }) {
  return (
    <div>
      <b className={tone}>{value}</b>
      <span>{label}</span>
    </div>
  );
}

export function ScoreBar({ name, score, grade, note, unavailable }: { name: string; score: number | null | undefined; grade?: string | null; note?: string; unavailable?: string | null }) {
  // A score the source could not compute shows its reason, not a number or an empty bar.
  if (unavailable || score == null) {
    return (
      <div className="lm-bar">
        <div className="h">
          <span>{name}</span>
        </div>
        <p>{unavailable ?? "Not scored: not enough data."}</p>
      </div>
    );
  }
  return (
    <div className="lm-bar">
      <div className="h">
        <span>{name}</span>
        <b>
          {Math.round(score)}
          {grade ? <small> {grade}</small> : null}
        </b>
      </div>
      <i>
        <u style={{ width: `${Math.max(0, Math.min(100, score))}%` }} />
      </i>
      {note ? <p>{note}</p> : null}
    </div>
  );
}

export function SourceError({ title, error, onRetry }: { title: string; error?: unknown; onRetry?: () => void }) {
  return (
    <div className="lm-warn">
      <b>{title}</b>
      {error instanceof Error ? error.message : "The source did not answer."}
      {onRetry ? (
        <div>
          <button type="button" className="lm-lnk" onClick={onRetry}>
            Retry
          </button>
        </div>
      ) : null}
    </div>
  );
}

export type SortDir = 1 | -1;
export function SortHead<K extends string>({ k, label, right, sort, dir, onSort }: { k: K; label: string; right?: boolean; sort: K; dir: SortDir; onSort(k: K): void }) {
  const on = sort === k;
  return (
    <th
      className={`sortb ${right ? "r" : ""}`}
      aria-sort={on ? (dir > 0 ? "ascending" : "descending") : "none"}
      tabIndex={0}
      onClick={() => onSort(k)}
      onKeyDown={(e) => e.key === "Enter" && onSort(k)}
    >
      {label}
      {on ? (dir > 0 ? " ↑" : " ↓") : ""}
    </th>
  );
}
