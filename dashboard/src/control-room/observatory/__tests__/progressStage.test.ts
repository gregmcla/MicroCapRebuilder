import { describe, expect, it } from "vitest";
import { progressStageVisual, runCandidates } from "../progressStage";

describe("Observatory backend-stage contract", () => {
  it("describes only the stage the backend emitted", () => {
    expect(progressStageVisual({ name: "pm_reading", at_ms: 42, payload: {} })).toMatchObject({
      id: "pm_reading",
      title: "PM DELIBERATING",
      kind: "pm",
    });
    expect(progressStageVisual(undefined)).toBeNull();
  });

  it("uses this run's scored cast and never invents a fallback board", () => {
    expect(runCandidates([])).toEqual([]);
    expect(runCandidates([
      {
        name: "scored",
        at_ms: 100,
        payload: { cast: [{ t: "abc", s: 71.4, sec: "Industrials" }] },
      },
    ])).toEqual([{ ticker: "ABC", score: 71.4, sector: "Industrials" }]);
  });

  it("does not expose pre-completion PM decisions in stage copy", () => {
    const visual = progressStageVisual({
      name: "pm_decided",
      at_ms: 200,
      payload: { buy_tickers: ["SECRET"], sell_tickers: ["HIDDEN"] },
    });
    expect(visual?.detail).not.toContain("SECRET");
    expect(visual?.detail).not.toContain("HIDDEN");
  });
});
