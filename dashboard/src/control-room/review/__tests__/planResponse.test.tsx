import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it, vi } from "vitest";
import type { ReviewedAction } from "../../lib/types";
import PlanResponse from "../PlanResponse";
import PlanResponseWorld from "../../world/PlanResponseWorld";
import ProposalRow from "../ProposalRow";
import { missing, notUsed, steered, unreadable } from "./planFixtures";

const text = (html: string) => html.replace(/<[^>]+>/g, " ").replace(/\s+/g, " ").replace(/&#x27;/g, "'");

describe.each([
  ["Classic", PlanResponse, "Your plan for this run", "The plan as written"],
  ["Liquid Metal", PlanResponseWorld, "Your Plan For This Run", "The Plan As Written"],
])("%s plan block", (_view, View, heading, writtenSummary) => {
  it("renders nothing when the run had no plan", () => {
    expect(renderToStaticMarkup(<View review={undefined} />)).toBe("");
    expect(renderToStaticMarkup(<View review={null} />)).toBe("");
  });

  it("says first that the plan could not be read", () => {
    const t = text(renderToStaticMarkup(<View review={unreadable} />));
    expect(t).toMatch(/could not be read/i);
    expect(t.indexOf("The desk's plan could not be read")).toBeLessThan(t.indexOf("active_plan.json"));
  });

  it("shows a steered run's answers, departures and the plan as written", () => {
    const t = text(renderToStaticMarkup(<View review={steered} />));
    expect(t).toContain(heading);
    expect(t).toContain("The plan said leave IBEX alone; I proposed selling IBEX because its stop broke at $10.90.");
    expect(t).toContain("Your plan named FRO; a safety check removed the sell");
    expect(t).toContain("Sell IBEX touches a name your plan limited: “Leave IBEX alone”");
    expect(t).toContain("No new energy names");
    expect(t).toContain(writtenSummary);
    expect(t).toContain("Approved Dec 11, 16:05, conversation as of Dec 11, 15:58.");
    expect(t).not.toMatch(/did not respond/);
  });

  it("puts the missing response before everything else", () => {
    const t = text(renderToStaticMarkup(<View review={missing} />));
    expect(t.indexOf("The PM did not respond to the plan.")).toBeGreaterThan(-1);
    expect(t.indexOf("The PM did not respond to the plan.")).toBeLessThan(t.indexOf("Your plan named FRO"));
  });

  it("shows the waiting plan open when this run did not use it", () => {
    const html = renderToStaticMarkup(<View review={notUsed} />);
    expect(text(html)).toContain("It is still waiting for the next Analyze.");
    expect(html).not.toContain("<details");
  });
});

describe("flagged proposal rows", () => {
  const ibex = {
    original: { proposal_id: "p-ibex", ticker: "IBEX", action_type: "SELL", shares: 300, price: 10.9, stop_loss: null, take_profit: null },
    decision: "APPROVE", ai_reasoning: "Stop broke.", confidence: 0.8,
  } as unknown as ReviewedAction;
  it.each([false, true])("carries the plain-text line (phone=%s)", (phone) => {
    const html = renderToStaticMarkup(
      <ProposalRow r={ibex} row={undefined} locked={false} dependent={false} fundCut={false} expanded={false}
        onToggleWhy={vi.fn()} dispatch={vi.fn()} phone={phone} planFlags={["Touches a name your plan limited: “Leave IBEX alone”"]} />,
    );
    expect(html).toContain("Touches a name your plan limited: “Leave IBEX alone”");
  });
});

describe("warned proposal rows", () => {
  const warning = "The PM’s reason mentions a stop breach, but the risk layer did not flag one. The price now is $12.50, 8.7% above the $11.50 stop.";
  const sell = {
    original: { proposal_id: "p-w", ticker: "WARN", action_type: "SELL", shares: 100, price: 12.5, stop_loss: null, take_profit: null },
    decision: "APPROVE", ai_reasoning: "Stop breached.", confidence: 0.8, warnings: [warning],
  } as unknown as ReviewedAction;
  it.each([false, true])("shows the warning before any decision is made (phone=%s)", (phone) => {
    const html = renderToStaticMarkup(
      <ProposalRow r={sell} row={undefined} locked={false} dependent={false} fundCut={false} expanded={false}
        onToggleWhy={vi.fn()} dispatch={vi.fn()} phone={phone} planFlags={sell.warnings} />,
    );
    expect(text(html)).toContain(warning);
    expect(html).not.toContain("is-accept");
  });
});
