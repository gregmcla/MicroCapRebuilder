import { describe, expect, it } from "vitest";
import type { ClosedTrade } from "../../../lib/types";
import {
  filterTraces,
  filterTrades,
  lineageEventSummary,
  lineageStatusLabel,
  mergeFactorRows,
} from "../derive";

describe("Portfolio Intelligence derivations", () => {
  it("merges efficacy and closed-trade factor evidence without fabricating values", () => {
    const rows = mergeFactorRows(
      {
        portfolio_id: "max2",
        generated_at: "2026-07-30",
        factors: {
          volume: { ic_mean: 0.09, n: 51, verdict: "PREDICTIVE" },
          momentum: { ic_mean: -0.02, n: 40, verdict: "NEUTRAL" },
        },
      },
      [
        {
          factor: "quality",
          win_rate: 42.9,
          total_trades: 77,
          total_contribution: -100,
          trend: "stable",
          best_regime: "BULL",
        },
        {
          factor: "price_momentum",
          win_rate: 40,
          total_trades: 77,
          total_contribution: -50,
          trend: "stable",
          best_regime: "BULL",
        },
      ],
    );
    expect(rows.map((row) => row.key)).toEqual(["volume", "price_momentum", "quality"]);
    expect(rows[0]).toMatchObject({ verdict: "PREDICTIVE", ic: 0.09, n: 51 });
    expect(rows[1]).toMatchObject({ verdict: "NEUTRAL", ic: -0.02, winRate: 40 });
    expect(rows[2]).toMatchObject({ verdict: "UNKNOWN", ic: null, winRate: 42.9 });
  });

  it("summarizes only fields supplied by a lineage event", () => {
    expect(
      lineageEventSummary({
        kind: "scored",
        timestamp: "2026-07-30",
        ticker: "ABBV",
        composite: 67.9,
        score_delta: 1.2,
      }),
    ).toBe("score 67.9 · Δ +1.2");
  });

  it("counts a cycle whose only accepted trade was trimmed as approved", () => {
    const now = new Date("2026-12-21T12:00:00Z").getTime();
    const trimmedOnly = {
      trace_id: "trace-trim",
      timestamp: "2026-12-20T12:00:00Z",
      approved: 0,
      modified: 1,
      vetoed: 0,
      counts_recorded: true,
      tickers: ["LIN"],
    };
    expect(filterTraces([trimmedOnly], "", "approved", "30D", now).map((t) => t.trace_id)).toEqual(["trace-trim"]);
    expect(filterTraces([{ ...trimmedOnly, modified: 0 }], "", "approved", "30D", now)).toEqual([]);
  });

  it("filters trade outcomes and trace outcomes independently", () => {
    const now = new Date("2026-07-30T12:00:00Z").getTime();
    const trades = [
      { ticker: "ABBV", exit_date: "2026-07-29", pnl_pct: 3, trade_id: "1" },
      { ticker: "CSX", exit_date: "2026-07-29", pnl_pct: -2, trade_id: "2" },
    ] as ClosedTrade[];
    expect(filterTrades(trades, "ABB", "gain", "30D", now).map((trade) => trade.trade_id)).toEqual(["1"]);
    expect(
      filterTraces(
        [
          {
            trace_id: "trace-1",
            timestamp: "2026-07-29T12:00:00Z",
            approved: 2,
            modified: 0,
            vetoed: 0,
            tickers: ["ABBV"],
          },
        ],
        "ABBV",
        "approved",
        "30D",
        now,
      ).map((trace) => trace.trace_id),
    ).toEqual(["trace-1"]);
  });
});

describe("lineageStatusLabel", () => {
  it("calls a trim that leaves shares partly sold and still held, never closed", () => {
    expect(lineageStatusLabel("partly_sold")).toBe("partly sold, still held");
    expect(lineageStatusLabel("partly_sold")).not.toMatch(/closed/);
    expect(lineageStatusLabel("closed")).toBe("closed");
    expect(lineageStatusLabel("held")).toBe("held");
    expect(lineageStatusLabel(undefined)).toBe("status unavailable");
  });
});
