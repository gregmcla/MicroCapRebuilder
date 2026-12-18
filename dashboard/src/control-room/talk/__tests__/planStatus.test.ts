import { describe, expect, it } from "vitest";
import { planLine } from "../planStatus";
import { plan } from "../../review/__tests__/planFixtures";

describe("planLine", () => {
  it("says nothing when the desk has no plan", () => {
    expect(planLine(undefined)).toBeNull();
    expect(planLine({ active: null, reusable: null, error: null })).toBeNull();
  });

  it("counts an active plan's limits and goals and offers Withdraw", () => {
    expect(planLine({ active: plan, reusable: null, error: null })).toMatchObject({
      kind: "active", action: "withdraw", text: "A plan is waiting for the next Analyze: 2 limits, 1 goal.",
    });
    expect(planLine({ active: { ...plan, limits: [], goals: [] }, reusable: null, error: null })?.text).toBe(
      "A plan is waiting for the next Analyze: notes only.",
    );
    expect(planLine({ active: { ...plan, goals: [] }, reusable: null, error: null })?.text).toBe(
      "A plan is waiting for the next Analyze: 2 limits, no goals.",
    );
  });

  it("offers a used or withdrawn plan again", () => {
    const used = { ...plan, retired: { event: "consumed", at: "2026-12-12T09:41:00", trace_id: "t" } };
    expect(planLine({ active: null, reusable: used, error: null })).toMatchObject({
      kind: "reusable", action: "reuse", text: "Your last plan was used by the Dec 12, 09:41 run.",
    });
    const gone = { ...plan, retired: { event: "withdrawn", at: "2026-12-12T09:41:00", trace_id: null } };
    expect(planLine({ active: null, reusable: gone, error: null })?.text).toBe("You withdrew your last plan on Dec 12, 09:41.");
  });

  it("says plainly that an unreadable plan will not steer the next run", () => {
    expect(planLine({ active: null, reusable: null, error: "bad json" })).toMatchObject({ kind: "error", action: null });
  });
});
