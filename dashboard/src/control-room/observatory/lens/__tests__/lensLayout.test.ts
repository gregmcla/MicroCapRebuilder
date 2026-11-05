import { describe, expect, it } from "vitest";
import type { AnalyzeProgressDoc } from "../../../../lib/api";
import maxDoc from "../__fixtures__/max.json";
import max2 from "../__fixtures__/max2.json";
import { buildRun } from "../lensModel";
import { headingWidth, layout } from "../lensLayout";

const run = buildRun(maxDoc as unknown as AnalyzeProgressDoc);

describe("layout", () => {
  for (const W of [1040, 1280, 1440]) {
    it(`gives every brief name a cell at ${W} wide`, () => {
      const l = layout(run, W, 640);
      for (const c of run.cast.slice(0, run.depth)) {
        if (c[2]) expect(l.cellOf(c[0]), c[0]).not.toBeNull();
      }
    });

    it(`never overlaps headings at ${W} wide`, () => {
      const l = layout(run, W, 640);
      l.secs.forEach((s, i) => {
        expect(s.w).toBeGreaterThanOrEqual(headingWidth(s.name) - 0.01);
        if (i) expect(l.secs[i - 1].x + l.secs[i - 1].w).toBeLessThanOrEqual(s.x + 0.01);
      });
      const last = l.secs[l.secs.length - 1];
      expect(last.x + last.w).toBeLessThanOrEqual(l.right + 0.01);
    });
  }

  it("spreads a 10-name board across its space", () => {
    const small = buildRun(max2 as unknown as AnalyzeProgressDoc);
    const l = layout(small, 1280, 640);
    expect(l.count).toBe(10);
    const last = l.secs[l.secs.length - 1];
    expect(last.x + last.w).toBeGreaterThan(l.left + (l.right - l.left) * 0.6);
  });

  it("skips names with no sector without an exception", () => {
    const r = { ...run, cast: [["AAA", 90, ""], ["BBB", 80, "Energy"]] as [string, number, string][], depth: 2 };
    const l = layout(r, 1280, 640);
    expect(l.cellOf("AAA")).toBeNull();
    expect(l.cellOf("BBB")).not.toBeNull();
  });

  it("has no cell for a named ticker off the board", () => {
    expect(layout(run, 1280, 640).cellOf("NOTHERE")).toBeNull();
  });

  it("is stable across frames", () => {
    const a = layout(run, 1280, 640),
      b = layout(run, 1280, 640);
    expect(a.map).toEqual(b.map);
    expect(a.secs.map((s) => s.x)).toEqual(b.secs.map((s) => s.x));
  });
});
