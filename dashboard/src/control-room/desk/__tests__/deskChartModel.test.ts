import { describe, expect, it } from "vitest";
import { intradaySeries, sessionSeries } from "../deskChartModel";

const day = (date: string, total_equity: number, day_pnl: number | null) => ({ date, total_equity, day_pnl });

describe("sessionSeries", () => {
  const points = [
    day("2025-12-30", 100_000, null),
    day("2025-12-31", 101_000, 1_000),
    day("2026-01-02", 102_010, 1_010),
    // a $50K deposit lands with a $0 day: it must not read as return
    day("2026-10-26", 152_010, 0),
    day("2026-10-27", 153_530.1, 1_520.1),
    day("2026-10-28", 153_530.1, 0),
    day("2026-10-29", 153_530.1, 0),
    day("2026-10-30", 153_530.1, 0),
    day("2026-11-02", 155_065.4, 1_535.3),
  ];
  const today = new Date(2026, 10, 2);

  it("starts YTD from the last session of the prior year", () => {
    const s = sessionSeries(points, "YTD", today)!;
    expect(s.values[0]).toBe(0);
    expect(s.values.length).toBe(8);
    expect(s.changeUsd).toBeCloseTo(1_010 + 1_520.1 + 1_535.3, 1);
  });

  it("keeps a deposit out of the curve", () => {
    const s = sessionSeries(points, "ALL", today)!;
    const deposit = s.values[3] - s.values[2];
    expect(deposit).toBeCloseTo(0, 6);
  });

  it("shows the last five sessions for a week", () => {
    expect(sessionSeries(points, "1W", today)!.values.length).toBe(6);
  });

  it("bases a month on the session before it opens", () => {
    const s = sessionSeries(points, "1M", today)!;
    expect(s.values.length).toBe(7);
  });

  it("needs two sessions", () => {
    expect(sessionSeries([points[0]], "ALL", today)).toBeNull();
  });
});

describe("intradaySeries", () => {
  it("measures the session from the prior close", () => {
    const s = intradaySeries(
      [{ t: "a", equity: 101 }, { t: "b", equity: 102 }],
      100,
    )!;
    expect(s.values).toEqual([0, expect.closeTo(1, 6), expect.closeTo(2, 6)]);
    expect(s.changeUsd).toBe(2);
  });
});
