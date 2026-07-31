import { describe, expect, it } from "vitest";
import { derive, reviewReducer, type ReviewModel } from "../state";
import type { ReviewedAction } from "../../lib/types";

const ra = (id: string, action: "BUY" | "SELL", ticker: string): ReviewedAction => ({
  original: {
    action_type: action,
    ticker,
    shares: 100,
    price: 10,
    stop_loss: 9,
    take_profit: 12,
    proposal_id: id,
  },
  decision: "APPROVE",
  ai_reasoning: "test",
  confidence: 0.9,
});

const rows = [ra("p1", "SELL", "AAA"), ra("p2", "SELL", "BBB"), ra("p3", "BUY", "CCC")];
const empty: ReviewModel = { rows: {}, armed: false };

describe("tri-state protocol (spec §3)", () => {
  it("undecided by default — nothing counts as decided", () => {
    const d = derive(rows, empty);
    expect(d.decidedCount).toBe(0);
    expect(d.allDecided).toBe(false);
  });

  it("a reject without a reason does not count as decided", () => {
    const m = reviewReducer(empty, { type: "decide", id: "p1", decision: "reject" });
    const d = derive(rows, m);
    expect(d.decidedCount).toBe(0);
    expect(d.rejectedCount).toBe(0);
  });

  it("the reason chip completes the decision", () => {
    let m = reviewReducer(empty, { type: "decide", id: "p1", decision: "reject" });
    m = reviewReducer(m, { type: "reason", id: "p1", reason: "SIZE" });
    const d = derive(rows, m);
    expect(d.decidedCount).toBe(1);
    expect(d.rejectedComplete).toEqual([{ proposal_id: "p1", reason_code: "SIZE", note: undefined }]);
  });

  it("a reason cannot be attached to a non-reject", () => {
    let m = reviewReducer(empty, { type: "decide", id: "p1", decision: "accept" });
    m = reviewReducer(m, { type: "reason", id: "p1", reason: "SIZE" });
    const d = derive(rows, m);
    expect(d.approvedIds).toEqual(["p1"]);
    expect(d.rejectedCount).toBe(0);
  });

  it("all decided gates on every line", () => {
    let m = empty;
    m = reviewReducer(m, { type: "decide", id: "p1", decision: "accept" });
    m = reviewReducer(m, { type: "decide", id: "p2", decision: "accept" });
    expect(derive(rows, m).allDecided).toBe(false);
    m = reviewReducer(m, { type: "decide", id: "p3", decision: "reject" });
    expect(derive(rows, m).allDecided).toBe(false); // reject incomplete
    m = reviewReducer(m, { type: "reason", id: "p3", reason: "TIMING" });
    expect(derive(rows, m).allDecided).toBe(true);
  });

  it("any decision change disarms (two-phase safety)", () => {
    let m: ReviewModel = { rows: { p1: { decision: "accept" } }, armed: true };
    m = reviewReducer(m, { type: "decide", id: "p2", decision: "accept" });
    expect(m.armed).toBe(false);
  });

  it("acceptAll approves every proposal, replaces rejects, and disarms", () => {
    const initial: ReviewModel = {
      rows: {
        p1: { decision: "reject", reason_code: "SIZE", note: "too large" },
        p2: { decision: "accept" },
      },
      armed: true,
    };
    const m = reviewReducer(initial, {
      type: "acceptAll",
      ids: rows.map((row) => row.original.proposal_id),
    });
    expect(derive(rows, m)).toMatchObject({
      allDecided: true,
      approvedIds: ["p1", "p2", "p3"],
      rejectedCount: 0,
    });
    expect(m.armed).toBe(false);
  });

  it("undecideMany clears the dependents (one-tap resolution)", () => {
    let m = empty;
    m = reviewReducer(m, { type: "decide", id: "p3", decision: "accept" });
    m = reviewReducer(m, { type: "undecideMany", ids: ["p3"] });
    expect(derive(rows, m).approvedIds).toEqual([]);
  });

  it("reapproveSells restores rejected funding (one-tap resolution)", () => {
    let m = empty;
    m = reviewReducer(m, { type: "decide", id: "p1", decision: "reject" });
    m = reviewReducer(m, { type: "reason", id: "p1", reason: "SIZE" });
    m = reviewReducer(m, { type: "reapproveSells", ids: ["p1"] });
    const d = derive(rows, m);
    expect(d.approvedIds).toEqual(["p1"]);
    expect(d.rejectedCount).toBe(0);
  });

  it("decide null returns a line to undecided", () => {
    let m = reviewReducer(empty, { type: "decide", id: "p1", decision: "accept" });
    m = reviewReducer(m, { type: "decide", id: "p1", decision: null });
    expect(derive(rows, m).decidedCount).toBe(0);
  });
});
