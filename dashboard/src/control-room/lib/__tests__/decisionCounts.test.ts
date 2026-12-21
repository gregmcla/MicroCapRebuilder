import { describe, expect, it } from "vitest";
import { decisionCounts, decisionCountsText, summaryEntries } from "../decisionCounts";

describe("Decision counts", () => {
  it("reads recorded counts as they are, zeros included", () => {
    expect(decisionCounts({ approved: 4, modified: 0, vetoed: 6, counts_recorded: true })).toEqual({ approved: 4, modified: 0, vetoed: 6 });
    expect(decisionCountsText({ approved: 4, modified: 2, vetoed: 6 })).toBe("4 approved, 2 trimmed, 6 rejected");
    expect(
      decisionCounts({ final_summary: { approved: 1, modified: 1, vetoed: 0, counts_recorded: true } }),
    ).toEqual({ approved: 1, modified: 1, vetoed: 0 });
  });

  it("never turns an old cycle's placeholder 0 into a count", () => {
    const old = decisionCounts({ approved: 3, modified: 0, vetoed: 0, counts_recorded: false });
    expect(old).toEqual({ approved: 3, modified: null, vetoed: null });
    expect(decisionCounts({ approved: 3, modified: 0, vetoed: 0 }).vetoed).toBeNull();
    expect(decisionCountsText(old)).toBe("3 approved (trimmed and rejected not recorded for this run)");
  });

  it("lists a trace summary in plain words and hides the internal flag", () => {
    const rows = summaryEntries({ total_proposed: 5, approved: 4, modified: 0, vetoed: 1, can_execute: true, counts_recorded: true });
    expect(rows).toEqual([
      ["Proposed", "5"], ["Approved", "4"], ["Trimmed", "0"], ["Rejected", "1"], ["Can execute", "Yes"],
    ]);
    const old = summaryEntries({ total_proposed: 5, approved: 5, modified: 0, vetoed: 0, can_execute: true });
    expect(old).toContainEqual(["Trimmed", "Not recorded"]);
    expect(old).toContainEqual(["Rejected", "Not recorded"]);
    expect(old.map(([k]) => k)).not.toContain("Counts recorded");
  });
});
