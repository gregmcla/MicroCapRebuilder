import { describe, expect, it } from "vitest";
import type { AnalyzeProgressDoc } from "../../../../lib/api";
import type { DecisionTraceDoc } from "../../../lib/types";
import maxDoc from "../__fixtures__/max.json";
import maxTrace from "../__fixtures__/max-trace.json";
import max2 from "../__fixtures__/max2.json";
import { industryLabel, tradeStateAt } from "../drawBook";
import { buildRun, cashAt, planRisk, replayClock, type LensTrade } from "../lensModel";

describe("planRisk", () => {
  const run = buildRun(maxDoc as unknown as AnalyzeProgressDoc, maxTrace as unknown as DecisionTraceDoc);

  it("adds up MAX's seven buys", () => {
    expect(planRisk(run.trades)).toEqual({ down: -582680, up: 1320820 });
  });
  it("does not count sells", () => {
    const sell = { ...run.trades[0], side: "sell" } as LensTrade;
    expect(planRisk([sell])).toEqual({ down: -0, up: 0 });
  });
  it("does not count rejected trades", () => {
    const rejected = { ...run.trades[0], state: "rejected" } as LensTrade;
    expect(planRisk([rejected])).toEqual({ down: -0, up: 0 });
  });
});

describe("cashAfter", () => {
  it("adds sells and subtracts buys", () => {
    const run = buildRun(max2 as unknown as AnalyzeProgressDoc);
    const clock = replayClock(run);
    const expected = run.trades.reduce((a, t) => a + (t.side === "buy" ? -1 : 1) * t.shares * t.price, run.cash0);
    expect(cashAt(run, clock.end, clock)).toBeCloseTo(expected, 4);
  });
});

describe("tradeStateAt", () => {
  const run = buildRun(maxDoc as unknown as AnalyzeProgressDoc, maxTrace as unknown as DecisionTraceDoc);
  const clock = replayClock(run);
  it("walks from proposed to checking to its result", () => {
    expect(tradeStateAt(run.trades[0], 0, clock.planAt(0) + 0.1, clock)).toBe("proposed");
    expect(tradeStateAt(run.trades[0], 0, clock.decided + 1, clock)).toBe("checking");
    expect(tradeStateAt(run.trades[0], 0, clock.passAt(0) + 1.1, clock)).toBe("passed");
  });
});

describe("industryLabel", () => {
  it("reads naturally", () => {
    expect(industryLabel("Software - Application")).toBe("Application Software");
    expect(industryLabel("Insurance - Property & Casualty")).toBe("Property & Casualty Insurance");
    expect(industryLabel("Beverages - Brewers")).toBe("Brewers");
    expect(industryLabel("Oil & Gas Midstream")).toBe("Oil & Gas Midstream");
    expect(industryLabel("")).toBe("");
  });
});
