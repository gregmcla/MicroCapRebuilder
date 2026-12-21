import { describe, expect, it } from "vitest";
import {
  eventRows,
  filterOperations,
  jobLabel,
  marketViewHeadline,
  marketViewHealth,
  scopedMarketViews,
  transactionRows,
} from "../derive";

describe("Operations Ledger derivations", () => {
  it("keeps source and scope on system events", () => {
    const rows = eventRows([
      {
        ts: "2026-07-30T18:00:00",
        kind: "SCAN",
        level: "warn",
        portfolio_id: "max2",
        text: "SCAN MAX2 degraded",
      },
    ]);
    expect(filterOperations(rows, "WARNINGS", "max2")).toMatchObject([
      { stream: "SCAN", source: "event ledger", portfolioId: "max2" },
    ]);
    expect(filterOperations(rows, "ALL", "max")).toEqual([]);
  });

  it("preserves transaction trace and proposal provenance", () => {
    const rows = transactionRows(
      [
        {
          transaction_id: "tx-1",
          date: "2026-07-30T10:00:00",
          ticker: "ABBV",
          action: "BUY",
          shares: 10,
          price: 20,
          total_value: 200,
          stop_loss: null,
          take_profit: null,
          reason: "approved",
          source_proposal_id: "proposal-1",
          source_trace_id: "trace-1",
        },
      ],
      "max2",
    );
    expect(rows[0]).toMatchObject({
      ticker: "ABBV",
      traceId: "trace-1",
      meta: { proposal_id: "proposal-1" },
    });
  });
});

describe("market view summaries", () => {
  const doc = {
    unknown_count: 1,
    views: [
      { symbol: "^GSPC", status: "OK", reason: null, trend: "UP" as const, weather: "STORMY" as const,
        bars_used: 502, last_bar_date: "2026-11-16", desks: ["max", "max2"], pm_desks: ["max", "max2"] },
      { symbol: "^RUT", status: "UNKNOWN", reason: "last bar 2026-11-10 is 4 sessions old",
        desks: ["asym"], pm_desks: ["asym"] },
      { symbol: "^MID", status: "OK", reason: null, trend: "DOWN" as const, weather: null,
        weather_reason: "no VIX bars", bars_used: 480, last_bar_date: "2026-11-16", desks: ["x"], pm_desks: [] },
    ],
  };

  it("scopes to the desk's own benchmark", () => {
    expect(scopedMarketViews(doc, "asym").map((v) => v.symbol)).toEqual(["^RUT"]);
    expect(scopedMarketViews(doc, null)).toHaveLength(3);
    expect(scopedMarketViews(undefined, null)).toEqual([]);
  });

  it("says what is known, and why not when it isn't", () => {
    expect(marketViewHeadline(doc.views[0])).toBe("Up, Stormy");
    expect(marketViewHeadline(doc.views[1])).toBe("Unknown");
    expect(marketViewHeadline(doc.views[2])).toBe("Down, Weather Unknown");
    expect(marketViewHealth(doc.views[0])).toBe("502 bars to 2026-11-16");
    expect(marketViewHealth(doc.views[1])).toBe("last bar 2026-11-10 is 4 sessions old");
    expect(marketViewHealth(doc.views[2])).toBe("480 bars to 2026-11-16; risk weather: no VIX bars");
  });
});

describe("Pipeline job labels", () => {
  const job = (over: Record<string, unknown>) => ({ status: "ok", ok: null, failed: null, ran_at: "06:41", ...over }) as Parameters<typeof jobLabel>[0];

  it("never calls an unreadable log a failure, and never shows 0 of 0", () => {
    expect(jobLabel(job({ status: "unknown", ran_at: null, reason: "no completion line" }))).toBe("Unknown");
    expect(jobLabel(job({ status: "ok" }))).toBe("OK");
    expect(jobLabel(job({ status: "ok", reason: "one or more desks flagged degraded" }))).toBe("OK, with warnings");
    expect(jobLabel(job({ status: "failed", reason: "The job exited with code 1." }))).toBe("Failed");
  });

  it("reads a job not yet due as not run yet, and execute by its approved trades", () => {
    expect(jobLabel(job({ status: "pending", ok: 0, failed: 0, ran_at: null }))).toBe("Not run yet");
    expect(jobLabel(job({ status: "by_approval", ran_at: null, trades: 3 }))).toBe("3 trades");
    expect(jobLabel(job({ status: "by_approval", ran_at: null, trades: 1 }))).toBe("1 trade");
    expect(jobLabel(job({ status: "by_approval", ran_at: null, trades: 0 }))).toBe("No trades");
  });

  it("keeps per-desk counts when the log has them, and separates a weekend from a missing run", () => {
    expect(jobLabel(job({ status: "ok", ok: 2, failed: 0 }))).toBe("2 of 2");
    expect(jobLabel(job({ status: "failed", ok: 2, failed: 1 }))).toBe("Failed, 1 of 3");
    expect(jobLabel(job({ status: "not_scheduled", ok: 0, failed: 0, ran_at: null }))).toBe("Market closed");
    expect(jobLabel(job({ status: "missing", ok: 0, failed: 0, ran_at: null }))).toBe("Missing");
    expect(jobLabel(undefined)).toBe("");
  });
});
