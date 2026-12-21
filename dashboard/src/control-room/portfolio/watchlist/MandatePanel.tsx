/** Classic Watchlist: what the desk's DNA keeps on and off the board. */
import type { MandateRow } from "../../lib/types";
import { actionKey, useMandateController, type MandateController } from "./mandateController";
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
} from "./mandateModel";

function Actions({ c, list, row }: { c: MandateController; list: MandateList; row: MandateRow }) {
  return (
    <div className="mandate-actions">
      {rowActions(list, row).map(({ label, action }) => (
        <button
          key={label}
          type="button"
          disabled={c.busyKey !== null}
          aria-busy={c.busyKey === actionKey(action)}
          onClick={() => c.act(action)}
        >
          {c.busyKey === actionKey(action) ? "Working…" : label}
        </button>
      ))}
    </div>
  );
}

function RowTable({ c, list, rows, empty }: { c: MandateController; list: MandateList; rows: MandateRow[]; empty: string }) {
  if (!rows.length) return <p className="mandate-empty">{empty}</p>;
  const all = c.expanded.has(list);
  const shown = all ? rows : rows.slice(0, ROWS_AT_FIRST);
  const overrides = list === "overrides";
  return (
    <>
      <div className="mandate-table-wrap">
        <table className="mandate-table">
          <thead>
            <tr>
              <th>Ticker</th>
              <th>Name</th>
              {overrides ? null : <th>Raw score</th>}
              {overrides ? null : <th>Rank</th>}
              <th>{overrides ? "Your setting" : "Reason"}</th>
              <th>Actions</th>
            </tr>
          </thead>
          <tbody>
            {shown.map((row) => {
              const flag = heldFlag(row);
              return (
                <tr key={row.ticker}>
                  <td className="mandate-ticker">
                    {row.ticker}
                    {flag ? <>{" "}<span className="mandate-held">{flag}</span></> : null}
                  </td>
                  <td className="mandate-name">{row.name}</td>
                  {overrides ? null : <td className="num">{row.score == null ? "" : row.score.toFixed(1)}</td>}
                  {overrides ? null : <td className="num">{row.rank ?? ""}</td>}
                  <td className="mandate-reason">{overrides ? overrideNote(row) : reasonText(row)}</td>
                  <td><Actions c={c} list={list} row={row} /></td>
                </tr>
              );
            })}
          </tbody>
        </table>
      </div>
      {!all && rows.length > shown.length ? (
        <button type="button" className="mandate-more" onClick={() => c.expand(list)}>
          Show all {rows.length}
        </button>
      ) : null}
    </>
  );
}

export function MandatePanelView({ c }: { c: MandateController }) {
  const doc = c.doc;
  if (c.loadError) {
    return (
      <section className="mandate-panel" aria-label="Mandate">
        <div className="watchlist-source-error">
          <b>Mandate unavailable</b>
          <span>{c.loadError instanceof Error ? c.loadError.message : "The source did not answer."}</span>
          <button type="button" onClick={c.retry}>Retry</button>
        </div>
      </section>
    );
  }
  if (!doc) {
    return (
      <section className="mandate-panel" aria-label="Mandate">
        <p className="mandate-empty">{c.loading ? "Reading the mandate…" : "The mandate is unavailable."}</p>
      </section>
    );
  }
  const lines = stateLines(doc);
  if (isBareOff(doc)) {
    return (
      <section className="mandate-panel" aria-label="Mandate">
        <h2>Mandate</h2>
        {lines.map((line) => <p key={line} className="mandate-line">{line}</p>)}
      </section>
    );
  }
  return (
    <section className="mandate-panel" aria-label="Mandate">
      <h2>Mandate</h2>
      <p className="mandate-summary">{summaryLine(doc)}</p>
      {lines.map((line) => <p key={line} className="mandate-line">{line}</p>)}
      {c.error ? <p className="mandate-error" role="alert">{c.error}</p> : null}
      {c.note ? <p className="mandate-line" role="status">{c.note}</p> : null}

      <div className="mandate-tools">
        <label className="mandate-search">
          <span>Ask about a company</span>
          <input
            type="text"
            value={c.query}
            placeholder="Ticker, for example ANT"
            autoComplete="off"
            spellCheck={false}
            onChange={(e) => c.setQuery(e.target.value)}
          />
        </label>
        {doc.mode !== "off" ? (
          <button type="button" className="mandate-pass-btn" disabled={c.passBusy || c.confirming || !doc.estimate} onClick={c.ask}>
            {c.passBusy ? "Judging…" : "Run a full pass"}
          </button>
        ) : null}
      </div>
      {c.answer ? <p className="mandate-answer" role="status">{c.answer}</p> : null}
      {c.confirming && doc.estimate ? (
        <div className="mandate-confirm" role="group" aria-label="Confirm the full pass">
          <p>{passConfirmText(doc.estimate)}</p>
          <div>
            <button type="button" onClick={c.start}>Start</button>
            <button type="button" onClick={c.cancel}>Cancel</button>
          </div>
        </div>
      ) : null}

      <h3>Excluded</h3>
      <RowTable c={c} list="excluded" rows={excludedRows(doc)} empty={EMPTY_EXCLUDED} />
      <h3>Borderline</h3>
      <RowTable c={c} list="borderline" rows={borderlineRows(doc)} empty={EMPTY_BORDERLINE} />
      <h3>Your overrides</h3>
      <RowTable c={c} list="overrides" rows={overrideRows(doc)} empty={EMPTY_OVERRIDES} />
    </section>
  );
}

export default function MandatePanel({ pid }: { pid: string }) {
  const c = useMandateController(pid);
  return <MandatePanelView c={c} />;
}
