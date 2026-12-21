import { describe, expect, it } from "vitest";
import { vsBenchmarkLabel } from "../vsBenchmark";

describe("vsBenchmarkLabel", () => {
  it("never calls the return difference alpha", () => {
    for (const m of [null, undefined, {}, { beta: 1 }, { beta: 0.62 }]) {
      expect(vsBenchmarkLabel(m)).not.toMatch(/alpha/i);
      expect(vsBenchmarkLabel(m, "title")).not.toMatch(/alpha/i);
    }
  });
  it("is the plain return difference at a beta of 1 (or none)", () => {
    expect(vsBenchmarkLabel({ beta: 1 })).toBe("Return vs benchmark");
    expect(vsBenchmarkLabel({ beta: 0 })).toBe("Return vs benchmark");
    expect(vsBenchmarkLabel(undefined, "title")).toBe("Return Vs Benchmark");
  });
  it("says so when the beta moves it off the plain difference", () => {
    expect(vsBenchmarkLabel({ beta: 0.62 })).toBe("Return vs benchmark, beta-adjusted");
    expect(vsBenchmarkLabel({ beta: 1.4 }, "title")).toBe("Return Vs Benchmark, Beta-Adjusted");
  });
});
