import { describe, expect, it } from "vitest";
import type { PortfolioState, Position, Snapshot } from "../../../lib/types";
import type { DeskStatus, Obligation } from "../../lib/types";
import { describeCall, deskSignal, lastSession, sessionDates, sessionLabel, snapshotSeries } from "../homeModel";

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

describe("snapshotSeries", () => {
  it("puts the desk and its own benchmark on one normalized scale", () => {
    const s = snapshotSeries([snap("2026-09-02", 100, 50), snap("2026-09-03", 110, 55), snap("2026-09-04", 105, 51)])!;
    expect(s.deskEnd).toBeCloseTo(5);
    expect(s.benchEnd).toBeCloseTo(2);
    expect(s.since).toBe("Sep 2");
  });
  it("needs three sessions before it draws anything", () => {
    expect(snapshotSeries([snap("2026-10-25", 100, 1)])).toBeNull();
  });
});

describe("deskSignal", () => {
  const state = { positions: [pos("APPN", 100, 96, -11375), pos("TRMD", 100, 97, 2000)] } as PortfolioState;
  it("names the losing position closest to its stop, never a winner", () => {
    expect(deskSignal("max2", [], undefined, state)).toEqual({ tone: "risk", text: "APPN 4.0% from stop" });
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

describe("describeCall", () => {
  it("summarizes the latest full Analyze in one line", () => {
    const out = describeCall({ trace_id: "t", timestamp: "2026-10-24T18:14:00", thesis: "Rotate.", buys: 3, sells: 1 });
    expect(out.thesis).toBe("Rotate.");
    expect(out.line).toMatch(/3 buys, 1 sell$/);
    expect(describeCall({ trace_id: "t", buys: 0, sells: 0 }).line).toBe("held");
    expect(describeCall(undefined)).toEqual({ thesis: "", line: "" });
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
