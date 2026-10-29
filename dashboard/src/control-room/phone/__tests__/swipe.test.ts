import { describe, expect, it } from "vitest";
import { axisOf, swipeDecision } from "../swipe";

const base = { dy: 0, width: 390, vx: 0, startedInNoSwipe: false };

describe("axisOf", () => {
  it("waits until the finger has moved 10px", () => {
    expect(axisOf(6, 2)).toBeNull();
  });
  it("locks horizontal only when sideways clearly dominates", () => {
    expect(axisOf(30, 10)).toBe("x");
    expect(axisOf(20, 18)).toBe("y");
  });
});

describe("swipeDecision", () => {
  it("commits a 120px drag on a 390px screen, to the next place for a leftward drag", () => {
    expect(swipeDecision({ ...base, dx: -120 })).toBe(1);
    expect(swipeDecision({ ...base, dx: 120 })).toBe(-1);
  });
  it("does not commit a short slow drag", () => {
    expect(swipeDecision({ ...base, dx: -40, vx: -0.1 })).toBe(0);
  });
  it("commits a short fast flick", () => {
    expect(swipeDecision({ ...base, dx: -40, vx: -0.8 })).toBe(1);
  });
  it("never commits a mostly vertical move", () => {
    expect(swipeDecision({ ...base, dx: -120, dy: 140 })).toBe(0);
  });
  it("never commits a gesture that started on a chart, sheet, field or wide table", () => {
    expect(swipeDecision({ ...base, dx: -200, vx: -1, startedInNoSwipe: true })).toBe(0);
  });
});
