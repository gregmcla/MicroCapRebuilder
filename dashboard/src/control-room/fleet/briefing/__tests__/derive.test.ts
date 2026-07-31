import { describe, expect, it } from "vitest";
import type { DigestPortfolio, OverviewData } from "../../../../lib/types";
import {
  fleetBookFacts,
  groupTickerExposure,
  modelSampleLabel,
  normalizeIndexSeries,
  sortDigestPortfolios,
} from "../derive";

const overview = {
  total_equity: 1_200,
  total_cash: 200,
  total_day_pnl: 10,
  total_unrealized_pnl: 30,
  total_all_time_pnl: 200,
  total_starting_capital: 1_000,
  total_return_pct: 20,
  total_roic_pct: 18,
  total_positions: 3,
  top_movers: [],
  bottom_movers: [],
  all_positions: [],
  portfolios: [
    { id: "a", name: "A", status: "active", exclude_from_aggregates: false },
    { id: "b", name: "B", status: "incubating", exclude_from_aggregates: true },
    { id: "c", name: "C", status: "paused", exclude_from_aggregates: false },
  ],
} as unknown as OverviewData;

describe("Fleet Briefing derivations", () => {
  it("derives aggregate book facts without remembering a roster", () => {
    expect(fleetBookFacts(overview)).toEqual({
      equity: 1200,
      startingCapital: 1000,
      allTimePnl: 200,
      returnPct: 20,
      roicPct: 18,
      deployed: 1000,
      cash: 200,
      positions: 3,
      activePortfolios: 1,
    });
  });

  it("never manufactures a performance history from a zero baseline", () => {
    expect(normalizeIndexSeries([100, 110, 99])).toEqual([0, 10.000000000000009, -1.0000000000000009]);
    expect(normalizeIndexSeries([0, 1, 2])).toEqual([]);
    expect(normalizeIndexSeries([100])).toEqual([]);
  });

  it("sorts comparison rows from the selected honest field", () => {
    const rows = [
      { id: "a", name: "Alpha", equity: 100, day_pct: -2, vs_bench_pct: 1 },
      { id: "b", name: "Beta", equity: 300, day_pct: 4, vs_bench_pct: -3 },
    ] as DigestPortfolio[];
    expect(sortDigestPortfolios(rows, "working").map((row) => row.id)).toEqual(["a", "b"]);
    expect(sortDigestPortfolios(rows, "today").map((row) => row.id)).toEqual(["b", "a"]);
    expect(sortDigestPortfolios(rows, "equity").map((row) => row.id)).toEqual(["b", "a"]);
  });

  it("groups only positions with verified positive market values", () => {
    const rows = groupTickerExposure(
      [
        { portfolio_id: "a", portfolio_name: "A", ticker: "XYZ", pnl: 0, pnl_pct: 0, market_value: 100 },
        { portfolio_id: "b", portfolio_name: "B", ticker: "xyz", pnl: 0, pnl_pct: 0, market_value: 50 },
        { portfolio_id: "a", portfolio_name: "A", ticker: "NOPE", pnl: 0, pnl_pct: 0 },
      ],
      1000,
    );
    expect(rows).toHaveLength(1);
    expect(rows[0]).toMatchObject({ ticker: "XYZ", marketValue: 150, fleetPct: 15 });
    expect(rows[0].portfolios.map((row) => row.id)).toEqual(["a", "b"]);
  });

  it("labels model samples explicitly", () => {
    expect(modelSampleLabel({ closed: 0 } as never)).toBe("NO CLOSED SAMPLE");
    expect(modelSampleLabel({ closed: 12 } as never)).toBe("LOW SAMPLE · 12 CLOSED");
    expect(modelSampleLabel({ closed: 30 } as never)).toBe("30 CLOSED TRADES");
  });
});
