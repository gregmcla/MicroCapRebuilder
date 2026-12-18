import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it, vi } from "vitest";
import { PlanStripView } from "../PlanStrip";
import { PlanLineWorldView } from "../../world/PlanLineWorld";
import { planLine } from "../../talk/planStatus";
import { plan } from "../../review/__tests__/planFixtures";

const text = (html: string) => html.replace(/<[^>]+>/g, " ").replace(/\s+/g, " ").replace(/&#x27;/g, "'");
const used = { ...plan, retired: { event: "consumed", at: "2026-12-12T09:41:00", trace_id: "t" } };

describe.each([
  ["Classic", PlanStripView, "Use it again", "Show the plan"],
  ["Liquid Metal", PlanLineWorldView, "Use It Again", "Show The Plan"],
])("%s desk plan line", (_v, View, reuse, show) => {
  const render = (doc: Parameters<typeof planLine>[0], error: string | null = null) =>
    renderToStaticMarkup(<View line={planLine(doc)} busy={false} error={error} onAction={vi.fn()} />);

  it("renders nothing with no plan", () => {
    expect(render({ active: null, reusable: null, error: null })).toBe("");
  });

  it("shows the active plan with Withdraw and the plan behind a disclosure", () => {
    const t = text(render({ active: plan, reusable: null, error: null }));
    expect(t).toContain("A plan is waiting for the next Analyze: 2 limits, 1 goal.");
    expect(t).toContain("Withdraw");
    expect(t).toContain(show);
    expect(t).toContain("“Leave IBEX alone”");
    expect(t).toContain("Approved Dec 11, 16:05, conversation as of Dec 11, 15:58.");
  });

  it("offers the last plan again", () => {
    const t = text(render({ active: null, reusable: used, error: null }));
    expect(t).toContain("Your last plan was used by the Dec 12, 09:41 run.");
    expect(t).toContain(reuse);
  });

  it("shows an action error", () => {
    expect(text(render({ active: plan, reusable: null, error: null }, "That plan is not the desk's active plan."))).toContain(
      "That plan is not the desk's active plan.",
    );
  });
});
