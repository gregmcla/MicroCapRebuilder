import { describe, expect, it } from "vitest";
import type { PortfolioState, Position, Snapshot } from "../../../lib/types";
import type { DeskStatus, Obligation } from "../../lib/types";
import { allTimeCurve, deskSignal, lastSession, sessionDates, sessionLabel, sessionMove, ytdReturn } from "../homeModel";

const snap = (date: string, total_equity: number, benchmark_value: number | null, day_pnl = 0): Snapshot => ({
  date, total_equity, benchmark_value, day_pnl, cash: 0, positions_value: total_equity, day_pnl_pct: 0,
});
const pos = (ticker: string, current_price: number, stop_loss: number, unrealized_pnl: number): Position =>
  ({ ticker, current_price, stop_loss, unrealized_pnl, effective_stop: null }) as unknown as Position;

describe("sessionMove", () => {
  it("uses the saved regular-session number, which leaves out after-hours prices", () => {
    const row = { ...snap("2026-11-06", 5_276_820, 1, -11_370), regular_session_pnl: -14_249 };
    const move = sessionMove(row);
    expect(move.pnl).toBe(-14_249);
    expect(move.pct).toBeCloseTo((-14_249 / (5_276_820 + 14_249)) * 100, 6);
  });
  it("falls back to the equity change on rows that have none", () => {
    expect(sessionMove({ ...snap("2026-10-22", 100, 1, -5), day_pnl_pct: -4.76 })).toEqual({ pnl: -5, pct: -4.76 });
    expect(sessionMove({ ...snap("2026-10-22", 100, 1, -5), day_pnl_pct: -4.76, regular_session_pnl: null }).pnl).toBe(-5);
  });
  it("counts a flat session as flat, not as missing", () => {
    expect(sessionMove({ ...snap("2026-11-06", 100, 1, -5), regular_session_pnl: 0 }).pnl).toBe(0);
  });
});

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

describe("ytdReturn", () => {
  const pt = (date: string, total_equity: number, day_pnl: number | null) => ({ date, total_equity, day_pnl });
  it("is the all-time return in the year MCR began", () => {
    expect(ytdReturn([[pt("2026-03-10", 100, null), pt("2026-10-27", 110, 1)]], 2026, 10.6)).toBe(10.6);
  });
  it("runs from Jan 1 once a new year starts, ignoring deposits", () => {
    // Desk A ends 2026 at 200 and earns 10 + 10; desk B is born in 2027 at 100 (then a
    // 50 deposit, no P&L that day) and earns 5. YTD = 25 / (200 + 100).
    const a = [pt("2026-12-31", 200, 2), pt("2027-01-02", 210, 10), pt("2027-01-03", 220, 10)];
    const b = [pt("2027-01-05", 100, 0), pt("2027-01-06", 155, 5)];
    expect(ytdReturn([a, b], 2027, 99)).toBeCloseTo((25 / 300) * 100);
  });
  it("waits for every desk's history", () => {
    expect(ytdReturn([[pt("2026-03-10", 100, null)], undefined], 2026, 10.6)).toBeNull();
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
