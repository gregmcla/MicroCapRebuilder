import { describe, expect, it } from "vitest";
import { posLabel, stopDistance, isHot, deskCodes, seriesReturn } from "../derive";
import type { Position } from "../types";

const pos = (over: Partial<Position>): Position => ({
  ticker: "TST",
  shares: 100,
  avg_cost_basis: 10,
  current_price: 10,
  market_value: 1000,
  unrealized_pnl: 0,
  unrealized_pnl_pct: 0,
  stop_loss: 9,
  take_profit: 12,
  entry_date: "2026-07-01",
  ...over,
});

describe("posLabel — the ambiguity-purged forms (spec §6)", () => {
  it("uncapped", () => {
    expect(posLabel(23, null)).toBe("23");
    expect(posLabel(23, null, true)).toBe("23 held · no cap");
  });
  it("capped within", () => {
    expect(posLabel(9, 10)).toBe("9 of 10");
    expect(posLabel(9, 10, true)).toBe("9 held · cap 10");
  });
  it("over cap is explicit, never 'Pos 10/9'", () => {
    expect(posLabel(10, 9)).toBe("10 held ⚠");
    expect(posLabel(10, 9, true)).toBe("10 held · cap 9 ⚠ over");
  });
});

describe("stopDistance / isHot", () => {
  it("uses effective stop over fixed stop", () => {
    const p = pos({ current_price: 100, stop_loss: 90, effective_stop: 95 });
    expect(stopDistance(p)).toBeCloseTo(5);
  });
  it("is a percent of the current price, not of the stop (ASML read 9.1% in one view and 10.0% in another)", () => {
    const p = pos({ current_price: 110, stop_loss: 90, effective_stop: 100 });
    expect(stopDistance(p)).toBeCloseTo(9.09, 2);
  });
  it("every view reads the same number: Book, position page and the server's precomputed field", async () => {
    const { operativeStop: inspectorStop } = await import("../../portfolio/position-inspector/derive");
    const { operativeStop: bookStop } = await import("../../world/model");
    const p = pos({ current_price: 110, stop_loss: 90, effective_stop: 100 });
    expect(inspectorStop(p).distancePct).toBeCloseTo(stopDistance(p)!, 6);
    expect(bookStop(p)).toBe(100);
    // A blank operative stop falls back to the fixed stop in every view.
    const fixedOnly = pos({ current_price: 110, stop_loss: 99, effective_stop: null });
    expect(bookStop(fixedOnly)).toBe(99);
    expect(inspectorStop(fixedOnly).distancePct).toBeCloseTo(stopDistance(fixedOnly)!, 6);
  });
  it("null when no stop armed", () => {
    expect(stopDistance(pos({ stop_loss: 0, effective_stop: null }))).toBeNull();
  });
  it("hot = close to stop AND losing (prototype ⚠ rule)", () => {
    expect(isHot(pos({ current_price: 100, stop_loss: 98, unrealized_pnl: -50 }))).toBe(true);
    expect(isHot(pos({ current_price: 100, stop_loss: 98, unrealized_pnl: 50 }))).toBe(false);
    expect(isHot(pos({ current_price: 100, stop_loss: 95, unrealized_pnl: -50 }))).toBe(false); // 5% away is not near
    expect(isHot(pos({ current_price: 100, stop_loss: 80, unrealized_pnl: -50 }))).toBe(false);
  });
});

describe("deskCodes", () => {
  it("assigns D-01… by registry order", () => {
    expect(deskCodes(["max", "max2"])).toEqual({ max: "D-01", max2: "D-02" });
  });
});

describe("seriesReturn", () => {
  it("ignores placeholder zero and non-finite snapshots", () => {
    expect(seriesReturn([0, Number.NaN, 100, 110])).toBeCloseTo(10);
  });

  it("returns zero when no honest comparison exists", () => {
    expect(seriesReturn([0, 0, 100])).toBe(0);
  });
});
