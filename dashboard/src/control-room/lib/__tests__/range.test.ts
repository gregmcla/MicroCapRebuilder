import { describe, expect, it } from "vitest";
import { monthsBefore, rangeStart, sliceByRange } from "../range";

const day = (date: string) => ({ date });
// One row per calendar day from 2026-06-01 to 2026-12-18.
const rows: Array<{ date: string }> = [];
for (let t = Date.UTC(2026, 5, 1); t <= Date.UTC(2026, 11, 18); t += 864e5) rows.push(day(new Date(t).toISOString().slice(0, 10)));

describe("calendar ranges", () => {
  it("counts months back from the end date and clamps short months", () => {
    expect(monthsBefore("2026-12-18", 1)).toBe("2026-11-18");
    expect(monthsBefore("2026-03-31", 1)).toBe("2026-02-28");
    expect(monthsBefore("2026-02-15", 3)).toBe("2025-11-15");
    expect(rangeStart("2026-12-18", "ALL")).toBeNull();
  });

  it("gives 1M, 3M, 6M and All different windows over the same history", () => {
    const start = (r: "1M" | "3M" | "6M" | "ALL") => sliceByRange(rows, r)[0].date;
    expect(start("1M")).toBe("2026-11-18");
    expect(start("3M")).toBe("2026-09-18");
    expect(start("6M")).toBe("2026-06-18");
    expect(start("ALL")).toBe("2026-06-01");
  });

  it("does not let sparse rows stretch a short range", () => {
    // A desk that snapshots weekly: the last 22 rows reach back five months, but 1M must not.
    const weekly = rows.filter((_, i) => i % 7 === 0);
    const end = weekly[weekly.length - 1].date;
    const shown = sliceByRange(weekly, "1M");
    expect(shown.length).toBeLessThanOrEqual(5);
    expect(shown.every((r) => r.date >= monthsBefore(end, 1))).toBe(true);
  });

  it("measures from a shared end date, so a desk that stopped in August falls out of a 1M window", () => {
    const stale = [day("2026-08-10"), day("2026-08-31")];
    expect(sliceByRange(stale, "1M", "2026-12-18")).toEqual([]);
    expect(sliceByRange([], "3M")).toEqual([]);
  });
});
