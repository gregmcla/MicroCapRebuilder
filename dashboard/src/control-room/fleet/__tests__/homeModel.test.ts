import { describe, expect, it } from "vitest";
import type { PortfolioState, Position, Snapshot } from "../../../lib/types";
import type { DeskStatus, Obligation } from "../../lib/types";
import { allTimeCurve, deskSignal, lastSession, sessionDates, sessionLabel } from "../homeModel";

const snap = (date: string, total_equity: number, benchmark_value: number | null, day_pnl = 0): Snapshot => ({
  date, total_equity, benchmark_value, day_pnl, cash: 0, positions_value: total_equity, day_pnl_pct: 0,
});
const pos = (ticker: string, current_price: number, stop_loss: number, unrealized_pnl: number): Position =>
  ({ ticker, current_price, stop_loss, unrealized_pnl, effective_stop: null }) as unknown as Position;

describe("lastSession", () => {
  it("skips weekend snapshots, which record off-session commits, not a session", () => {
    const rows = [snap("2026-10-22", 100, 1), snap("2026-10-23", 101, 1, 850), snap("2026-10-25", 99, 1, -5750)];
    expect(lastSession(rows)?.date).toBe("2026-10-23");
    expect(sessionLabel("2026-10-23")).toBe("Fri");
    expect(lastSession([])).toBeNull();
  });
});

describe("allTimeCurve", () => {
  const pt = (date: string, total_equity: number, day_pnl: number | null) => ({ date, total_equity, day_pnl });
  it("chains daily P&L so a deposit is not a gain", () => {
    // +10 on 100, then +5 on 155 after a 45 deposit: 1.10 × (160/155) − 1.
    const curve = allTimeCurve([pt("2026-03-10", 100, null), pt("2026-03-11", 110, 10), pt("2026-03-12", 160, 5)])!;
    expect(curve[0]).toBe(0);
    expect(curve[1]).toBeCloseTo(10);
    expect(curve[2]).toBeCloseTo((1.1 * (160 / 155) - 1) * 100);
  });
  it("needs three sessions before it draws anything", () => {
    expect(allTimeCurve([pt("2026-10-27", 100, 0)])).toBeNull();
  });
});

describe("deskSignal", () => {
  const state = { positions: [pos("APPN", 100, 98, -11375), pos("TRMD", 100, 99, 2000)] } as PortfolioState;
  it("names the losing position closest to its stop, never a winner", () => {
    expect(deskSignal("max2", [], undefined, state)).toEqual({ tone: "risk", text: "APPN 2.0% from stop" });
  });
  it("reads a price under its stop as below it", () => {
    const breached = { positions: [pos("PBR-A", 20, 23.5, -128000)] } as PortfolioState;
    expect(deskSignal("max2", [], undefined, breached)?.text).toBe("PBR-A 17.5% below stop");
  });
  it("puts a waiting review ahead of everything else", () => {
    const review = { kind: "pending_batch", portfolio_id: "max2", batch: { total: 7, buys: 7, sells: 0 } } as Obligation;
    expect(deskSignal("max2", [review], undefined, state)).toEqual({ tone: "review", text: "7 to review" });
  });
  it("says nothing for a calm desk", () => {
    expect(deskSignal("calm", [], { analyzing: false } as DeskStatus, { positions: [] } as unknown as PortfolioState)).toBeNull();
  });
});

describe("sessionDates", () => {
  it("ends on the last weekday and counts weekdays only", () => {
    const dates = sessionDates(6, new Date("2026-10-25T12:00:00"));
    expect(dates).toHaveLength(6);
    expect(dates.at(-1)?.getDay()).toBe(5);
    expect(dates.every((d) => d.getDay() !== 0 && d.getDay() !== 6)).toBe(true);
  });
});
