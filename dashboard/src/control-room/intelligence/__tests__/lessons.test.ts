import { describe, expect, it } from "vitest";
import { lessonAction, lessonFacts, mergeLessons, normalizeClaim, reachCount, type Lesson } from "../lessons";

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
    expect(lessonFacts(lesson({}))).toEqual(["Based On 14 Trades, 64% Won", "Numbers Checked Against Trades", "From 2026-06-01"]);
    const weak = lessonFacts(lesson({ checked_against_ledger: false, earlier_dna: true, retirement_proposed: true, sample_size: 1, win_rate: null, first_seen: null }));
    expect(weak).toEqual(["Model Says 1 Trade", "Numbers Not Checked", "Written Under An Earlier DNA", "The Model Suggests Retiring It"]);
  });

  it("shows no count rather than a guess", () => {
    for (const none of [null, 0, -2, 3.5]) {
      expect(lessonFacts(lesson({ sample_size: none, win_rate: 0.5 })).join("|")).not.toMatch(/Based On|Model Says|Won/);
    }
    expect(lessonFacts(lesson({ sample_size: 7, win_rate: null }))[0]).toBe("Based On 7 Trades");
  });
});

describe("merging same-wording lessons", () => {
  it("normalizes case, spacing and end punctuation only", () => {
    expect(normalizeClaim("  Entries  in BULL fail. ")).toBe(normalizeClaim("entries in bull fail"));
    expect(normalizeClaim("Entries in BULL fail")).not.toBe(normalizeClaim("Entries in BULL failed"));
  });

  it("collapses identical wording on one row that acts on one record", () => {
    const rows = mergeLessons([
      lesson({ id: "a", status: "approved", sample_size: 14 }),
      lesson({ id: "b", status: "not_approved", sample_size: 15, claim: "a  claim." }),
      lesson({ id: "c", claim: "A different claim" }),
    ]);
    expect(rows.map((r) => r.id)).toEqual(["a", "c"]);
    expect(rows[0].copies).toBe(2);
    expect(lessonAction(rows[0])).toEqual({ decision: "demote", label: "Demote" });
    expect(lessonFacts(rows[0])).toContain("Same Wording Recorded 2 Times");
    expect(lessonFacts(rows[1]).join("|")).not.toMatch(/Same Wording/);
  });

  it("keeps different regimes and empty wording apart", () => {
    expect(mergeLessons([lesson({ id: "a", regime: "BULL" }), lesson({ id: "b", regime: "SIDEWAYS" })])).toHaveLength(2);
    expect(mergeLessons([lesson({ id: "a", claim: "" }), lesson({ id: "b", claim: " " })])).toHaveLength(2);
  });

  it("never merges an earlier-DNA record with a current one", () => {
    const rows = mergeLessons([lesson({ id: "old", status: "approved", earlier_dna: true }), lesson({ id: "cur", earlier_dna: false })]);
    expect(rows.map((r) => r.id)).toEqual(["old", "cur"]);
  });

  it("says when several copies are approved and counts rows that reach the PM", () => {
    const rows = mergeLessons([
      lesson({ id: "a", status: "approved" }), lesson({ id: "b", status: "approved" }),
      lesson({ id: "c", status: "not_approved", claim: "Other" }),
    ]);
    expect(lessonFacts(rows[0])).toContain("Same Wording Recorded 2 Times, 2 Approved");
    expect(reachCount(rows)).toBe(1);
  });
});
