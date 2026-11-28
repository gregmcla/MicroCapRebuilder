// Book tab: every holding, sortable. Same numbers as the orbs above it.
import { useMemo, useState } from "react";
import type { PortfolioState, Position } from "../../../lib/types";
import { pct, usd } from "../../lib/format";
import { useTradeReviews } from "../../lib/hooks";
import { to } from "../../router";
import { sectorCss } from "../engine/scene";
import { operativeStop } from "../model";
import { SortHead, type SortDir } from "./common";
import MissionPanel from "./MissionPanel";

type Key = "ticker" | "sector" | "value" | "share" | "day" | "pnl" | "ret" | "stop" | "target" | "held" | "real";
const TEXT_KEYS: Key[] = ["ticker", "sector"];
const SHORT_SECTOR: [string, string][] = [
  ["Communication Services", "Communication"],
  ["Financial Services", "Financials"],
  ["Consumer ", ""],
  ["Basic Materials", "Materials"],
];
const shortSector = (s: string) => SHORT_SECTOR.reduce((v, [a, b]) => v.replace(a, b), s);

function daysHeld(entry: string): number | null {
  const t = new Date(`${entry.slice(0, 10)}T12:00:00`).getTime();
  return Number.isFinite(t) ? Math.max(0, Math.round((Date.now() - t) / 864e5)) : null;
}

export default function BookTab({ pid, name, state }: { pid: string; name: string; state: PortfolioState | undefined }) {
  const [sort, setSort] = useState<Key>("value");
  const [dir, setDir] = useState<SortDir>(-1);
  const reviews = useTradeReviews(pid);
  const realized = useMemo(() => {
    const m = new Map<string, number>();
    (reviews.data?.trades ?? []).forEach((t) => m.set(t.ticker, (m.get(t.ticker) ?? 0) + (t.pnl ?? 0)));
    return m;
  }, [reviews.data?.trades]);
  const equity = state?.total_equity ?? 0;
  const rows = useMemo(() => {
    const out = (state?.positions ?? []).map((p: Position) => {
      const stop = operativeStop(p);
      const sector = (p as { sector?: string | null }).sector ?? "";
      return {
        p,
        sector,
        value: p.market_value,
        share: equity ? (p.market_value / equity) * 100 : 0,
        day: p.day_change ?? null,
        pnl: p.unrealized_pnl,
        ret: p.unrealized_pnl_pct,
        stop: stop ? (p.current_price / stop - 1) * 100 : null,
        target: p.take_profit ? (p.take_profit / p.current_price - 1) * 100 : null,
        held: daysHeld(p.entry_date),
        real: realized.get(p.ticker) ?? null,
      };
    });
    const get = (r: (typeof out)[number]): string | number => {
      if (sort === "ticker") return r.p.ticker;
      return r[sort] ?? -Infinity;
    };
    return out.sort((a, b) => {
      const A = get(a);
      const B = get(b);
      return (A < B ? -1 : A > B ? 1 : 0) * dir;
    });
  }, [state?.positions, equity, realized, sort, dir]);
  const onSort = (k: Key) => {
    if (k === sort) setDir((d) => (d > 0 ? -1 : 1));
    else {
      setSort(k);
      setDir(TEXT_KEYS.includes(k) ? 1 : -1);
    }
  };
  const head = { sort, dir, onSort };
  const n = state?.positions.length ?? 0;
  return (
    <section className="lm-sec">
      <h2>Book</h2>
      <p className="lm-lead">
        {name}, {n} {n === 1 ? "position" : "positions"}
      </p>
      <MissionPanel pid={pid} config={state?.config as Record<string, unknown> | undefined} />
      {!state ? (
        <p className="lm-empty">Reading the book…</p>
      ) : n === 0 ? (
        <p className="lm-empty">No open positions. Analyze can propose the first ones.</p>
      ) : (
        <table className="lm-tb">
          <thead>
            <tr>
              <SortHead k="ticker" label="Ticker" {...head} />
              <SortHead k="sector" label="Sector" {...head} />
              <SortHead k="value" label="Value" right {...head} />
              <SortHead k="share" label="Share" right {...head} />
              <SortHead k="day" label="Today" right {...head} />
              <SortHead k="pnl" label="Open P&L" right {...head} />
              <SortHead k="ret" label="Return" right {...head} />
              <SortHead k="stop" label="To Stop" right {...head} />
              <SortHead k="target" label="To Target" right {...head} />
              <SortHead k="held" label="Held" right {...head} />
              <SortHead k="real" label="Realized" right {...head} />
            </tr>
          </thead>
          <tbody>
            {rows.map((r) => {
              const open = () => {
                location.hash = to.position(pid, r.p.ticker);
              };
              return (
                <tr key={`${r.p.ticker}:${pid}`} tabIndex={0} onClick={open} onKeyDown={(e) => e.key === "Enter" && open()}>
                  <td style={{ fontWeight: 600 }}>{r.p.ticker}</td>
                  <td style={{ color: r.sector ? sectorCss(r.sector) : undefined }}>{shortSector(r.sector)}</td>
                  <td className="r">{usd(r.value)}</td>
                  <td className="r">{r.share.toFixed(1)}%</td>
                  <td className={`r ${r.day == null ? "" : r.day >= 0 ? "pos" : "neg"}`}>{r.day == null ? "" : usd(r.day, { sign: true })}</td>
                  <td className={`r ${r.pnl >= 0 ? "pos" : "neg"}`}>{usd(r.pnl, { sign: true })}</td>
                  <td className={`r ${r.ret >= 0 ? "pos" : "neg"}`}>{pct(r.ret)}</td>
                  <td className={`r ${r.stop != null && r.stop < 3 ? "amb" : ""}`}>{r.stop == null ? "" : r.stop < 0 ? `${Math.abs(r.stop).toFixed(1)}% Below` : `${r.stop.toFixed(1)}%`}</td>
                  <td className="r">{r.target == null ? "" : `${r.target.toFixed(1)}%`}</td>
                  <td className="r">{r.held == null ? "" : r.held === 1 ? "1 Day" : `${r.held} Days`}</td>
                  <td className={`r ${!r.real ? "" : r.real > 0 ? "pos" : "neg"}`}>{r.real ? usd(r.real, { sign: true }) : ""}</td>
                </tr>
              );
            })}
          </tbody>
        </table>
      )}
    </section>
  );
}
