import { describe, expect, it } from "vitest";
import { eventRows, filterOperations, transactionRows } from "../derive";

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
