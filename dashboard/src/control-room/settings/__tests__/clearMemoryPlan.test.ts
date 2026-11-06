import { describe, expect, it } from "vitest";
import { formatDay, optionCount, resultLines, type MemorySummary } from "../clearMemoryPlan";

const summary: MemorySummary = {
  has_journal: true, journal_versions: 42, write_ups_owed: 1, proposal_notes: 0,
  lessons: 15, lessons_approved: 0, history_hidden_before: null, last_cleared_at: null,
};

describe("optionCount", () => {
  it("says nothing until the summary loads", () => {
    expect(optionCount("notes", undefined)).toBe("");
  });
  it("counts only what is there", () => {
    expect(optionCount("notes", summary)).toBe("A journal, 42 past versions, 1 write-up owed.");
    expect(optionCount("lessons", summary)).toBe(
      "15 lessons to clear. None are approved, so none reach Analyze today.");
  });
  it("says when there is nothing to clear", () => {
    const empty = { ...summary, has_journal: false, journal_versions: 0, write_ups_owed: 0, lessons: 0 };
    expect(optionCount("notes", empty)).toBe("No notes to clear.");
    expect(optionCount("lessons", empty)).toBe("No lessons to clear.");
  });
  it("says when approved lessons would go too", () => {
    expect(optionCount("lessons", { ...summary, lessons_approved: 1 })).toBe(
      "15 lessons to clear, including 1 approved. Approved lessons can reach Analyze, and clearing them stops that.");
  });
  it("mentions an earlier history cutoff", () => {
    expect(optionCount("history", summary)).toBe("");
    expect(optionCount("history", { ...summary, history_hidden_before: "2026-11-06" })).toBe(
      "Already hidden from before Nov 6, 2026.");
  });
});

describe("resultLines", () => {
  const base = { cleared_at: "2026-11-06T15:00:00", archive: null, history_hidden_before: null };
  it("reports only what was chosen", () => {
    expect(resultLines({
      ...base, options: { notes: false, lessons: true, history: false },
      counts: { lessons: 2, lessons_approved: 1 },
    })).toEqual(["2 lessons cleared, including 1 approved."]);
  });
  it("reports all three", () => {
    expect(resultLines({
      ...base, history_hidden_before: "2026-11-06",
      options: { notes: true, lessons: true, history: true },
      counts: { journal_versions: 1, write_ups: 2, proposal_notes: 1, lessons: 0 },
    })).toEqual([
      "Notes cleared: 1 journal version, 2 write-ups owed, 1 note on waiting proposals.",
      "0 lessons cleared.",
      "The PM no longer sees anything from before Nov 6, 2026.",
    ]);
  });
});

describe("formatDay", () => {
  it("keeps a bare date on its own day in any timezone", () => {
    expect(formatDay("2026-11-06")).toBe("Nov 6, 2026");
  });
  it("leaves an unreadable value as it is", () => {
    expect(formatDay("soon")).toBe("soon");
  });
});
