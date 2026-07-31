import { describe, expect, it } from "vitest";
import type { ClosedTrade, Snapshot } from "../../../../lib/types";
import { filterSnapshots, rebaseSeries, snapshotFacts, sortClosedTrades } from "../derive";

const snapshots = [
  { date: "2026-01-01", total_equity: 100 },
  { date: "2026-06-01", total_equity: 120 },
  { date: "2026-07-15", total_equity: 90 },
  { date: "2026-07-30", total_equity: 110 },
] as Snapshot[];

describe("History derivations", () => {
  it("filters honest windows relative to the latest recorded snapshot", () => {
    expect(filterSnapshots(snapshots, "1M").map((row) => row.date)).toEqual([
      "2026-07-15",
      "2026-07-30",
    ]);
    expect(filterSnapshots(snapshots, "3M").map((row) => row.date)).toEqual([
      "2026-06-01",
      "2026-07-15",
      "2026-07-30",
    ]);
    expect(filterSnapshots(snapshots, "YTD")).toHaveLength(4);
  });

  it("calculates return, peak, and peak-to-trough drawdown without zero baselines", () => {
    expect(snapshotFacts(snapshots, 100)).toEqual({
      start: 100,
      current: 110,
      peak: 120,
      peakDate: "2026-06-01",
      returnPct: 10,
      maxDrawdownPct: -25,
    });
    expect(snapshotFacts([], 0).returnPct).toBeNull();
  });

  it("sorts closed trades newest first", () => {
    const trades = [
      { trade_id: "a", exit_date: "2026-07-01" },
      { trade_id: "b", exit_date: "2026-07-29" },
    ] as ClosedTrade[];
    expect(sortClosedTrades(trades).map((trade) => trade.trade_id)).toEqual(["b", "a"]);
  });

  it("rebases comparable series without inventing a zero baseline", () => {
    const rebased = rebaseSeries([50, 55, 45]);
    expect(rebased).toHaveLength(3);
    expect(rebased[0]).toBeCloseTo(100);
    expect(rebased[1]).toBeCloseTo(110);
    expect(rebased[2]).toBeCloseTo(90);
    expect(rebaseSeries([0, 10])).toEqual([]);
  });
});
