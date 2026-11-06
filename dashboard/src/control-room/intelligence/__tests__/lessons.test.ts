import { describe, expect, it } from "vitest";
import { lessonAction, lessonFacts, type Lesson } from "../lessons";

const lesson = (over: Partial<Lesson>): Lesson => ({
  id: "o1", claim: "A claim", status: "not_approved", regime: "BULL", sample_size: 14, win_rate: 0.64,
  checked_against_ledger: true, first_seen: "2026-06-01T00:00:00Z", earlier_dna: false,
  retirement_proposed: false, ...over,
});

describe("lesson rows", () => {
  it("offers the one action each status allows", () => {
    expect(lessonAction(lesson({}))?.decision).toBe("approve");
    expect(lessonAction(lesson({ status: "approved" }))?.decision).toBe("demote");
    expect(lessonAction(lesson({ status: "lapsed" }))?.label).toBe("Approve Again");
    expect(lessonAction(lesson({ status: "promoted" }))).toBeNull();
    expect(lessonAction(lesson({ status: "retired" }))).toBeNull();
  });

  it("states the evidence plainly", () => {
    expect(lessonFacts(lesson({}))).toEqual(["14 Trades, 64% Won", "Numbers Checked Against Trades", "From 2026-06-01"]);
    const weak = lessonFacts(lesson({ checked_against_ledger: false, earlier_dna: true, retirement_proposed: true, sample_size: 1, win_rate: null, first_seen: null }));
    expect(weak).toEqual(["1 Trade", "Numbers Not Checked", "Written Under An Earlier DNA", "The Model Suggests Retiring It"]);
  });
});
