/** The holdings ledger: one sortable table, with dollars beside percents. */

import { useLayoutEffect, useRef, useState } from "react";
import type { PortfolioState, Position, SessionFigures } from "../../lib/types";
import { isHot, stopDistance } from "../lib/derive";
import { pct, sgn, usd } from "../lib/format";
import { extendedLabel, moveTone, sessionLabel } from "../lib/sessionFigures";
import { heldDays, quoteIntegrity } from "../portfolio/position-inspector/derive";
import { to } from "../router";
import { loadSort, nextSort, saveSort, sortRows, type LedgerKey, type LedgerSort } from "./ledgerModel";

/** Stop on the left, target on the right, a tick at the entry price and a dot
 * at today's price; the stretch from stop to price burns red when it is short
 * and the position is losing. */
function StopRange({ position, hot }: { position: Position; hot: boolean }) {
  const stop = position.effective_stop || position.stop_loss;
  const price = position.current_price;
  const entry = position.avg_cost_basis;
  if (!stop || !price) return <span className="hc-range none" />;
  const lo = Math.min(stop, price, entry);
  const hi = Math.max(position.take_profit || Math.max(price, entry) * 1.12, price, entry);
  const at = (v: number) => `${(((v - lo) / (hi - lo || 1)) * 100).toFixed(2)}%`;
  return (
    <span
      className={`hc-range${hot ? " near" : ""}`}
      title={`Stop ${usd(stop, { cents: true })} · Entry ${usd(entry, { cents: true })} · Now ${usd(price, { cents: true })}${
        position.take_profit ? ` · Target ${usd(position.take_profit, { cents: true })}` : ""
      }`}
      aria-hidden="true"
    >
      <i className="track" />
      <i
        className="fuse"
        style={{ left: at(Math.min(stop, price)), width: `calc(${at(Math.max(stop, price))} - ${at(Math.min(stop, price))})` }}
      />
      <i className="stop" style={{ left: at(stop) }} />
      {position.take_profit ? <i className="target" style={{ left: at(position.take_profit) }} /> : null}
      <i className="entry" style={{ left: at(entry) }} />
      <i className={`now ${sgn(position.unrealized_pnl)}`} style={{ left: at(price) }} />
    </span>
  );
}

function Two({ a, b, tone }: { a: string; b: string; tone: string }) {
  return (
    <span className={`two ${tone}`}>
      <span>{a}</span>
      <span>{b}</span>
    </span>
  );
}

function Heading({ k, label, sort, onSort, left }: { k: LedgerKey; label: string; sort: LedgerSort; onSort: (k: LedgerKey) => void; left?: boolean }) {
  const on = sort.key === k;
  return (
    <th className={left ? "left" : undefined} aria-sort={on ? (sort.dir < 0 ? "descending" : "ascending") : "none"}>
      <button type="button" onClick={() => onSort(k)}>
        {label}
        {on ? (sort.dir < 0 ? " ▼" : " ▲") : ""}
      </button>
    </th>
  );
}

const QUOTE_WORD = { failed: "Failed", missing: "No Quote", stale: "Stale" } as const;

/** Rows glide to their new place when the order changes. */
function useGlide(order: string) {
  const body = useRef<HTMLTableSectionElement>(null);
  const tops = useRef(new Map<string, number>());
  useLayoutEffect(() => {
    const el = body.current;
    if (!el) return;
    const reduced = window.matchMedia?.("(prefers-reduced-motion: reduce)").matches;
    const next = new Map<string, number>();
    el.querySelectorAll<HTMLElement>("tr[data-k]").forEach((row) => {
      const key = row.dataset.k!;
      const top = row.getBoundingClientRect().top;
      next.set(key, top);
      const was = tops.current.get(key);
      if (reduced || was == null || Math.abs(was - top) < 1) return;
      row.animate?.([{ transform: `translateY(${was - top}px)` }, { transform: "none" }], {
        duration: 240,
        easing: "cubic-bezier(.2,.7,.2,1)",
      });
    });
    tops.current = next;
  }, [order]);
  return body;
}

export default function Ledger({
  pid,
  state,
  figures,
  selectedTicker,
}: {
  pid: string;
  state: PortfolioState;
  figures: SessionFigures;
  selectedTicker?: string | null;
}) {
  const [sort, setSort] = useState<LedgerSort>(loadSort);
  const onSort = (k: LedgerKey) => {
    const next = nextSort(sort, k);
    setSort(next);
    saveSort(next);
  };
  const rows = sortRows(state.positions, sort, (p) => quoteIntegrity(state, p).state !== "current");
  const body = useGlide(rows.map((p) => p.ticker).join(","));
  const ext = extendedLabel(figures);
  const open = state.positions.reduce((sum, p) => sum + p.unrealized_pnl, 0);
  const cost = state.positions.reduce((sum, p) => sum + p.market_value - p.unrealized_pnl, 0);
  const value = state.positions.reduce((sum, p) => sum + p.market_value, 0);
  const columns = ext ? 7 : 6;
  return (
    <div className="ltwrap">
      <table className="lt">
        <thead>
          <tr>
            <Heading k="pos" label="Position" sort={sort} onSort={onSort} left />
            <Heading k="val" label="Value" sort={sort} onSort={onSort} />
            <Heading k="reg" label={sessionLabel(figures)} sort={sort} onSort={onSort} />
            {ext ? <Heading k="ah" label={ext} sort={sort} onSort={onSort} /> : null}
            <Heading k="open" label="Open P&L" sort={sort} onSort={onSort} />
            <Heading k="stop" label="To Stop" sort={sort} onSort={onSort} />
            <Heading k="held" label="Held" sort={sort} onSort={onSort} />
          </tr>
        </thead>
        <tbody ref={body}>
          {rows.map((p) => {
            const sd = stopDistance(p);
            const hot = isHot(p);
            const quote = quoteIntegrity(state, p);
            const held = heldDays(p.entry_date);
            const href = to.position(pid, p.ticker);
            const selected = selectedTicker?.toUpperCase() === p.ticker.toUpperCase();
            const regPct = p.regular_session_change_pct ?? p.day_change_pct;
            const regUsd = p.regular_session_change ?? p.day_change;
            const go = () => {
              window.location.hash = href.slice(1);
            };
            return (
              <tr
                key={`${p.ticker}:${pid}`}
                data-k={p.ticker}
                role="link"
                tabIndex={0}
                aria-label={`Inspect ${p.ticker} position`}
                className={[hot ? "hot" : "", selected ? "sel" : ""].filter(Boolean).join(" ")}
                onClick={go}
                onKeyDown={(event) => {
                  if (event.key !== "Enter" && event.key !== " ") return;
                  event.preventDefault();
                  go();
                }}
              >
                <td className="left tk">{p.ticker}</td>
                <td>{usd(p.market_value, { compact: true })}</td>
                <td>
                  {quote.state !== "current" ? (
                    <span className="q" title={quote.label}>
                      {QUOTE_WORD[quote.state]}
                    </span>
                  ) : regPct == null ? (
                    <span className="q">—</span>
                  ) : (
                    <Two a={pct(regPct)} b={regUsd == null ? "" : usd(regUsd, { sign: true, compact: true })} tone={moveTone(regPct)} />
                  )}
                </td>
                {ext ? (
                  <td>
                    {quote.state !== "current" ? (
                      <span className="q">—</span>
                    ) : p.extended_hours_change_pct ? (
                      <Two
                        a={pct(p.extended_hours_change_pct)}
                        b={usd(p.extended_hours_change ?? 0, { sign: true, compact: true })}
                        tone={moveTone(p.extended_hours_change_pct)}
                      />
                    ) : (
                      <span className="q" title="No trade outside regular hours yet">
                        —
                      </span>
                    )}
                  </td>
                ) : null}
                <td>
                  <Two
                    a={pct(p.unrealized_pnl_pct)}
                    b={usd(p.unrealized_pnl, { sign: true, compact: true })}
                    tone={moveTone(p.unrealized_pnl_pct)}
                  />
                </td>
                <td className={sd != null && sd < 3 ? "near" : ""}>
                  <StopRange position={p} hot={hot} />
                  {sd == null ? "—" : sd < 0 ? `${Math.abs(sd).toFixed(1)}% below` : `${sd.toFixed(1)}%`}
                </td>
                <td>{held == null ? "—" : `${held}d`}</td>
              </tr>
            );
          })}
          {rows.length === 0 ? (
            <tr>
              <td colSpan={columns} className="lt-empty">
                No positions. While a desk is incubating, the PM researches but cannot execute.
              </td>
            </tr>
          ) : null}
        </tbody>
        {rows.length ? (
          <tfoot>
            <tr>
              <td className="left">Total</td>
              <td>{usd(value, { compact: true })}</td>
              <td>
                <Two a={pct(figures.regular_pct)} b={usd(figures.regular_pnl, { sign: true, compact: true })} tone={moveTone(figures.regular_pct)} />
              </td>
              {ext ? (
                <td>
                  <Two a={pct(figures.extended_pct)} b={usd(figures.extended_pnl, { sign: true, compact: true })} tone={moveTone(figures.extended_pct)} />
                </td>
              ) : null}
              <td>
                <Two a={pct(cost > 0 ? (open / cost) * 100 : 0)} b={usd(open, { sign: true, compact: true })} tone={moveTone(open)} />
              </td>
              <td />
              <td />
            </tr>
          </tfoot>
        ) : null}
      </table>
    </div>
  );
}
