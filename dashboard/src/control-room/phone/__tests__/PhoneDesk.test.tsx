import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";
import type { PortfolioState, PortfolioSummary, Position, SessionFigures } from "../../../lib/types";
import { nextSort } from "../../desk/ledgerModel";
import { to } from "../../router";
import { PhoneDeskView, PhoneHoldingsTable } from "../PhoneDesk";

const pos = (ticker: string, reg: number, ext = 0) =>
  ({
    ticker,
    market_value: 1000,
    unrealized_pnl: 10,
    unrealized_pnl_pct: 1,
    regular_session_change: reg * 10,
    regular_session_change_pct: reg,
    extended_hours_change: ext * 10,
    extended_hours_change_pct: ext,
    stop_distance_pct: 5,
    entry_date: "2026-10-01",
    current_price: 10,
  }) as Position;

const positions = [pos("AAA", 1, 0.2), pos("BBB", 3, 0.4), pos("CCC", 2, 0)];
const figures: SessionFigures = { session_date: "2026-11-04", is_today: true, regular_pnl: 5, regular_pct: 0.5, extended_pnl: 0, extended_pct: 0, extended_kind: null };
const withExt: SessionFigures = { ...figures, extended_kind: "after_hours", extended_pnl: 1, extended_pct: 0.1 };

function table(sort = { key: "val", dir: -1 } as Parameters<typeof nextSort>[0], f = figures) {
  return renderToStaticMarkup(<PhoneHoldingsTable pid="max" positions={positions} figures={f} sort={sort} onSort={() => {}} />);
}
const order = (html: string) => [...html.matchAll(/data-k="([A-Z]+)"/g)].map((m) => m[1]);

function view(session: SessionFigures = figures) {
  const summary = { id: "max", name: "MAX", equity: 1000, cash: 10, total_return_pct: 5, all_time_pnl: 50, sparkline: [], session } as unknown as PortfolioSummary;
  const state = { positions, stale_alerts: {}, price_failures: [], session } as unknown as PortfolioState;
  return renderToStaticMarkup(<PhoneDeskView pid="max" summary={summary} state={state} obligations={[]} journal={null} />);
}

describe("PhoneHoldingsTable", () => {
  it("orders rows by the chosen heading, and a second tap reverses", () => {
    const first = nextSort({ key: "val", dir: -1 }, "reg");
    expect(order(table(first))).toEqual(["BBB", "CCC", "AAA"]);
    expect(order(table(nextSort(first, "reg")))).toEqual(["AAA", "CCC", "BBB"]);
    expect(table(first)).toContain('aria-sort="descending"');
  });

  it("shows the after-hours line only with an extended kind", () => {
    expect(table()).not.toContain("After ");
    expect(table(undefined, withExt)).toContain("After +0.20%");
  });

  it("keeps a way into each position", () => {
    expect(table()).toContain(`href="${to.position("max", "AAA")}"`);
  });
});

describe("PhoneDeskView", () => {
  it("shows Today, and After Hours only when there is an extended kind", () => {
    expect(view()).toContain("Today");
    expect(view()).not.toContain("After Hours");
    expect(view(withExt)).toContain("After Hours");
  });

  it("keeps All-Time and Open P&L", () => {
    expect(view()).toContain("All-Time");
    expect(view()).toContain("Open P&amp;L");
  });
});
