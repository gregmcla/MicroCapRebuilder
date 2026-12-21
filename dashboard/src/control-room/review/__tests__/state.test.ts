import { describe, expect, it } from "vitest";
import {
  derive,
  executionDisposition,
  isWarned,
  quoteProvenanceLabel,
  reviewReducer,
  type ReviewModel,
} from "../state";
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

  it("a pass is decided with no reason, is not an approval or a reject, and is listed for execute", () => {
    let m = reviewReducer(empty, { type: "decide", id: "p1", decision: "pass" });
    m = reviewReducer(m, { type: "decide", id: "p2", decision: "accept" });
    const d = derive(rows, m);
    expect(d.decidedCount).toBe(2);
    expect(d.passedIds).toEqual(["p1"]);
    expect(d.approvedIds).toEqual(["p2"]);
    expect(d.rejectedComplete).toEqual([]);
    expect(d.rejectedCount).toBe(0);
  });

  it("a reason cannot be attached to a pass", () => {
    let m = reviewReducer(empty, { type: "decide", id: "p1", decision: "pass" });
    m = reviewReducer(m, { type: "reason", id: "p1", reason: "SIZE" });
    expect(m.rows["p1"].reason_code).toBeUndefined();
    expect(derive(rows, m).rejectedCount).toBe(0);
  });

  it("passing every line counts as all decided", () => {
    let m = empty;
    for (const r of rows) m = reviewReducer(m, { type: "decide", id: r.original.proposal_id, decision: "pass" });
    const d = derive(rows, m);
    expect(d.allDecided).toBe(true);
    expect(d.approvedIds).toEqual([]);
    expect(d.passedIds).toHaveLength(3);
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

describe("execution result semantics", () => {
  it("never presents a retryable zero-fill attempt as execution-dropped success", () => {
    expect(executionDisposition(200, 0, 4, { retryable: true })).toEqual({
      label: "RETRYABLE",
      cls: "mixed",
    });
    expect(executionDisposition(200, 0, 4)).toEqual({
      label: "EXECUTION_DROPPED",
      cls: "bad",
    });
  });

  it("keeps HTTP failure, blocked, partial, and full outcomes distinct", () => {
    expect(executionDisposition(500, 0, 2).label).toBe("FAILED");
    expect(executionDisposition(200, 0, 2, { blocked: true }).label).toBe("RETRYABLE");
    expect(executionDisposition(200, 1, 2).label).toBe("PARTIALLY_FILLED");
    expect(executionDisposition(200, 2, 2).label).toBe("FILLED");
  });

  it("surfaces observed-price provenance without calling it live", () => {
    expect(quoteProvenanceLabel({
      source: "yfinance_last_observed_1m",
      quote_at: "2026-08-04T19:20:00-04:00",
      age_seconds: 1_020,
      quote_session: "AFTER_HOURS",
      execution_session: "AFTER_HOURS",
      is_live: false,
      policy: "bounded_last_observed_1m",
    })).toBe(
      "last observed 1m · AFTER_HOURS · 17m old · 2026-08-04T19:20:00-04:00",
    );
    expect(quoteProvenanceLabel({
      source: "yfinance_extended_1m",
      quote_at: "2026-08-04T19:20:00-04:00",
      age_seconds: 1_020,
      quote_session: "AFTER_HOURS",
      execution_session: "AFTER_HOURS",
      is_live: false,
      policy: "bounded_last_observed_1m",
    })).toContain("observed extended 1m");
  });
});

import { closeoutLine, deskJournalOn } from "../state";

describe("closeoutLine", () => {
  it("names the journal only when the desk writes one", () => {
    expect(deskJournalOn({ journal_enabled: false })).toBe(false);
    expect(deskJournalOn({})).toBe(true);
    expect(deskJournalOn(undefined)).toBeNull();
    expect(closeoutLine(false, true)).toBe("This batch is closed. The journal and evaluation record are being written from this result.");
    expect(closeoutLine(false, false)).toBe("This batch is closed. The evaluation record is being written from this result. The journal is off for this desk, so no journal entry is written.");
    expect(closeoutLine(false, null)).not.toMatch(/journal/i);
    expect(closeoutLine(true, false)).toContain("The journal is off for this desk.");
    expect(closeoutLine(true, null)).not.toMatch(/journal/i);
  });
});

describe("isWarned", () => {
  it("is true only for a trade carrying at least one warning line", () => {
    const plain = ra("a", "SELL", "AAA");
    expect(isWarned(plain)).toBe(false);
    expect(isWarned({ ...plain, warnings: [] })).toBe(false);
    expect(isWarned({ ...plain, warnings: ["The PM’s reason mentions a stop breach, but the risk layer did not flag one."] })).toBe(true);
  });
});
