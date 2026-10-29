import { describe, expect, it } from "vitest";
import { isNear, rangeGeometry, holdingRange } from "../rangeMath";
import { firstProse } from "../journalText";

describe("rangeGeometry", () => {
  it("maps the shared −15% to +30% scale onto 0–1, with now at a third", () => {
    expect(rangeGeometry(-15, 30, null)).toEqual({ stopX: 0, nowX: 1 / 3, targetX: 1, entryX: null });
  });
  it("clamps values beyond the scale", () => {
    const g = rangeGeometry(-40, 80, 50);
    expect(g.stopX).toBe(0);
    expect(g.targetX).toBe(1);
    expect(g.entryX).toBe(1);
  });
});

describe("isNear", () => {
  it("flags a stop closer than 3%", () => {
    expect(isNear(-2.9)).toBe(true);
    expect(isNear(-3)).toBe(false);
  });
});

describe("holdingRange", () => {
  it("uses the operative stop distance when the risk layer has one", () => {
    const r = holdingRange({ current_price: 53.77, stop_loss: 47.8, take_profit: 66, avg_cost_basis: 53.12, stop_distance_pct: 8.85 });
    expect(r.stopPct).toBeCloseTo(-8.85);
    expect(r.targetPct).toBeCloseTo(22.75, 1);
    expect(r.entryPct).toBeCloseTo(-1.21, 1);
  });
  it("falls back to the fixed stop", () => {
    const r = holdingRange({ current_price: 100, stop_loss: 95, take_profit: 120, avg_cost_basis: 100, stop_distance_pct: null });
    expect(r.stopPct).toBeCloseTo(-5);
  });
});

describe("firstProse", () => {
  it("skips the ledger stamp, execution record and headings, and returns the PM's first paragraph", () => {
    const md = [
      "> `[LEDGER AT WRITE TIME ...]`",
      "",
      "<!--MCR:BEGIN EXECUTION RECORD-->",
      "> `[EXECUTION RECORD ...]`",
      "> No actions were proposed this cycle.",
      "<!--MCR:END EXECUTION RECORD-->",
      "",
      "## Thesis",
      "",
      "No exposure thesis is active. Non-deployment is an evidence decision.",
      "",
      "Second paragraph.",
    ].join("\n");
    expect(firstProse(md)).toBe("No exposure thesis is active. Non-deployment is an evidence decision.");
  });
  it("returns null when there is no prose", () => {
    expect(firstProse("> `[stamp]`\n\n## Thesis")).toBeNull();
  });
});
