// Mandate: what the desk's DNA keeps on and off its watchlist. Same content, order, actions and words as Classic.
import { useMemo, useState } from "react";
import type { MandateRow } from "../../lib/types";
import { actionKey, useMandateController, type MandateController } from "../../portfolio/watchlist/mandateController";
import {
  EMPTY_BORDERLINE,
  EMPTY_EXCLUDED,
  EMPTY_OVERRIDES,
  ROWS_AT_FIRST,
  borderlineRows,
  excludedRows,
  heldFlag,
  isBareOff,
  overrideNote,
  overrideRows,
  passConfirmText,
  reasonText,
  rowActions,
  stateLines,
  summaryLine,
  type MandateList,
} from "../../portfolio/watchlist/mandateModel";
import { SortHead, SourceError, type SortDir } from "./common";
import { titleWords } from "./text";

type Key = "order" | "ticker" | "score" | "rank";

function Actions({ c, list, row }: { c: MandateController; list: MandateList; row: MandateRow }) {
  return (
    <div className="lm-mand-actions">
      {rowActions(list, row).map(({ label, action }) => (
        <button
          key={label}
          type="button"
          className="lm-btn sm"
          disabled={c.busyKey !== null}
          aria-busy={c.busyKey === actionKey(action)}
          onClick={() => c.act(action)}
        >
          {c.busyKey === actionKey(action) ? "Working…" : titleWords(label)}
        </button>
      ))}
    </div>
  );
}

function RowTable({ c, list, rows, empty }: { c: MandateController; list: MandateList; rows: MandateRow[]; empty: string }) {
  const [sort, setSort] = useState<Key>("order");
  const [dir, setDir] = useState<SortDir>(-1);
  const sorted = useMemo(() => {
    if (sort === "order") return rows;
    return [...rows].sort((a, b) => {
      const A = sort === "ticker" ? a.ticker : sort === "score" ? (a.score ?? -Infinity) : (a.rank ?? Infinity);
      const B = sort === "ticker" ? b.ticker : sort === "score" ? (b.score ?? -Infinity) : (b.rank ?? Infinity);
      return (A < B ? -1 : A > B ? 1 : 0) * dir;
    });
  }, [rows, sort, dir]);
  if (!rows.length) return <p className="lm-empty">{empty}</p>;
  const onSort = (k: Key) => {
    if (k === sort) setDir((d) => (d > 0 ? -1 : 1));
    else {
      setSort(k);
      setDir(k === "ticker" || k === "rank" ? 1 : -1);
    }
  };
  const head = { sort, dir, onSort };
  const all = c.expanded.has(list);
  const shown = all ? sorted : sorted.slice(0, ROWS_AT_FIRST);
  const overrides = list === "overrides";
  return (
    <>
      <div className="lm-mand-wrap">
        <table className="lm-tb">
          <thead>
            <tr>
              {overrides ? <th>Ticker</th> : <SortHead k="ticker" label="Ticker" {...head} />}
              <th>Name</th>
              {overrides ? null : <SortHead k="score" label="Raw score" right {...head} />}
              {overrides ? null : <SortHead k="rank" label="Rank" right {...head} />}
              <th>{overrides ? "Your Setting" : "Reason"}</th>
              <th>Actions</th>
            </tr>
          </thead>
          <tbody>
            {shown.map((row) => {
              const flag = heldFlag(row);
              return (
                <tr key={row.ticker}>
                  <td style={{ fontWeight: 600 }}>
                    {row.ticker}
                    {flag ? <>{" "}<span className="lm-mand-held">{flag}</span></> : null}
                  </td>
                  <td className="lm-mand-name">{row.name}</td>
                  {overrides ? null : <td className="r">{row.score == null ? "" : row.score.toFixed(1)}</td>}
                  {overrides ? null : <td className="r">{row.rank ?? ""}</td>}
                  <td className="lm-mand-reason">{overrides ? overrideNote(row) : reasonText(row)}</td>
                  <td><Actions c={c} list={list} row={row} /></td>
                </tr>
              );
            })}
          </tbody>
        </table>
      </div>
      {!all && sorted.length > shown.length ? (
        <button type="button" className="lm-btn sm lm-mand-more" onClick={() => c.expand(list)}>
          Show All {sorted.length}
        </button>
      ) : null}
    </>
  );
}

export function MandateSectionView({ c }: { c: MandateController }) {
  const doc = c.doc;
  if (c.loadError) {
    return (
      <section className="lm-sec lm-mand">
        <h2>Mandate</h2>
        <SourceError title="Mandate Unavailable" error={c.loadError} onRetry={c.retry} />
      </section>
    );
  }
  if (!doc) {
    return (
      <section className="lm-sec lm-mand">
        <h2>Mandate</h2>
        <p className="lm-empty">{c.loading ? "Reading the mandate…" : "The mandate is unavailable."}</p>
      </section>
    );
  }
  const lines = stateLines(doc);
  if (isBareOff(doc)) {
    return (
      <section className="lm-sec lm-mand">
        <h2>Mandate</h2>
        {lines.map((line) => <p key={line} className="lm-lead">{line}</p>)}
      </section>
    );
  }
  return (
    <section className="lm-sec lm-mand">
      <h2>Mandate</h2>
      <p className="lm-lead">{summaryLine(doc)}</p>
      {lines.map((line) => <p key={line} className="lm-lead detail">{line}</p>)}
      {c.error ? (
        <p className="lm-warn" role="alert">
          <b>That Did Not Finish</b>
          {c.error}
        </p>
      ) : null}
      {c.note ? <p className="lm-note" role="status">{c.note}</p> : null}

      <div className="lm-mand-tools">
        <label className="lm-fld lm-mand-search">
          <span>Ask About A Company</span>
          <input
            type="text"
            className="lm-input"
            value={c.query}
            placeholder="Ticker, for example ANT"
            autoComplete="off"
            spellCheck={false}
            onChange={(e) => c.setQuery(e.target.value)}
          />
        </label>
        {doc.mode !== "off" ? (
          <button type="button" className="lm-btn sm" disabled={c.passBusy || c.confirming || !doc.estimate} onClick={c.ask}>
            {c.passBusy ? "Judging…" : "Run A Full Pass"}
          </button>
        ) : null}
      </div>
      {c.answer ? <p className="lm-lead" role="status">{c.answer}</p> : null}
      {c.confirming && doc.estimate ? (
        <div className="lm-mand-confirm" role="group" aria-label="Confirm the full pass">
          <p>{passConfirmText(doc.estimate)}</p>
          <div>
            <button type="button" className="lm-btn sm pri" onClick={c.start}>Start</button>
            <button type="button" className="lm-btn sm" onClick={c.cancel}>Cancel</button>
          </div>
        </div>
      ) : null}

      <h3>Excluded</h3>
      <RowTable c={c} list="excluded" rows={excludedRows(doc)} empty={EMPTY_EXCLUDED} />
      <h3>Borderline</h3>
      <RowTable c={c} list="borderline" rows={borderlineRows(doc)} empty={EMPTY_BORDERLINE} />
      <h3>Your Overrides</h3>
      <RowTable c={c} list="overrides" rows={overrideRows(doc)} empty={EMPTY_OVERRIDES} />
    </section>
  );
}

export default function MandateSection({ pid }: { pid: string }) {
  const c = useMandateController(pid);
  return <MandateSectionView c={c} />;
}
