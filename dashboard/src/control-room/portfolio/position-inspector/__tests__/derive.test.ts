import { describe, expect, it } from "vitest";
import type { Position, Transaction } from "../../../../lib/types";
import {
  bookDateMs,
  heldDays,
  marketTimeMilliseconds,
  moveInspectorSection,
  operativeStop,
  positionAllocation,
  quoteIntegrity,
  transactionContext,
  tickerTransactions,
} from "../derive";

const position: Position = {
  ticker: "ABCD",
  shares: 100,
  avg_cost_basis: 8,
  current_price: 10,
  market_value: 1000,
  unrealized_pnl: 200,
  unrealized_pnl_pct: 25,
  stop_loss: 8.5,
  take_profit: 14,
  entry_date: "2026-07-01",
};

describe("Position Inspector derivations", () => {
  it("uses the operative stop before the fixed fallback", () => {
    expect(
      operativeStop({ ...position, effective_stop: 9, effective_stop_type: "trailing_stop" }),
    ).toEqual({ price: 9, type: "trailing stop", distancePct: 10 });
    expect(operativeStop(position)).toEqual({ price: 8.5, type: "fixed", distancePct: 15 });
    expect(operativeStop({ ...position, stop_distance_pct: 99 }).distancePct).toBe(15);
  });

  it("does not invent a holding duration for an invalid entry date", () => {
    expect(heldDays("not-a-date", Date.UTC(2026, 6, 30))).toBeNull();
    expect(heldDays("2026-07-29", new Date(2026, 6, 30, 12).getTime())).toBe(2);
  });

  it("reads a bare book date as that local day, not the evening before", () => {
    // CART entered 2026-10-29 showed "Entered Oct 28" and "Held 2 days" that night.
    expect(new Date(bookDateMs("2026-10-29")).getDate()).toBe(29);
    expect(heldDays("2026-10-29", new Date(2026, 9, 29, 23).getTime())).toBe(1);
    expect(bookDateMs("2026-10-29T22:25:45")).toBe(new Date("2026-10-29T22:25:45").getTime());
  });

  it("distinguishes current, stale, failed, and missing quotes", () => {
    expect(quoteIntegrity({ stale_alerts: {}, price_failures: [] }, position).state).toBe(
      "current",
    );
    expect(
      quoteIntegrity({ stale_alerts: { ABCD: 2 }, price_failures: [] }, position).state,
    ).toBe("stale");
    expect(
      quoteIntegrity({ stale_alerts: {}, price_failures: ["ABCD"] }, position).state,
    ).toBe("failed");
    expect(
      quoteIntegrity(
        { stale_alerts: {}, price_failures: [] },
        { ...position, current_price: 0 },
      ).state,
    ).toBe("missing");
  });

  it("calculates both total-equity and invested-book concentration", () => {
    expect(positionAllocation(position, { total_equity: 5000, positions_value: 4000 })).toEqual({
      equityPct: 20,
      investedPct: 25,
    });
    expect(positionAllocation(position, { total_equity: 0, positions_value: 0 })).toEqual({
      equityPct: null,
      investedPct: null,
    });
  });

  it("filters ticker transactions case-insensitively and sorts newest first", () => {
    const rows = [
      { ticker: "abcd", date: "2026-07-01" },
      { ticker: "EFGH", date: "2026-07-30" },
      { ticker: "ABCD", date: "2026-07-12" },
    ] as Transaction[];
    expect(tickerTransactions(rows, "ABCD").map((row) => row.date)).toEqual([
      "2026-07-12",
      "2026-07-01",
    ]);
  });

  it("supports wrapped arrow navigation plus Home and End", () => {
    expect(moveInspectorSection("position", "ArrowLeft")).toBe("actions");
    expect(moveInspectorSection("actions", "ArrowRight")).toBe("position");
    expect(moveInspectorSection("risk", "Home")).toBe("position");
    expect(moveInspectorSection("risk", "End")).toBe("actions");
  });

  it("normalizes chart timestamps supplied in seconds or milliseconds", () => {
    expect(marketTimeMilliseconds(1785369600)).toBe(1785369600000);
    expect(marketTimeMilliseconds(1785369600000)).toBe(1785369600000);
    expect(marketTimeMilliseconds(Number.NaN)).toBeNull();
  });

  it("extracts readable PM reasoning from a serialized transaction rationale", () => {
    const row = {
      trade_rationale: JSON.stringify({ ai_reasoning: "Recorded PM thesis" }),
      reason: "fallback reason",
    } as Transaction;
    expect(transactionContext(row, "none")).toBe("Recorded PM thesis");
    expect(transactionContext({ ...row, trade_rationale: "plain text" }, "none")).toBe(
      "plain text",
    );
  });
});
