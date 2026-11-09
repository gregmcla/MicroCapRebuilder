import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it, vi } from "vitest";
import type { ReviewedAction } from "../../lib/types";
import ProposalRow from "../ProposalRow";
import type { RowDecision } from "../state";

const fro = {
  original: { proposal_id: "p-fro", ticker: "FRO", action_type: "BUY", shares: 20000, price: 53.12, stop_loss: 47.8, take_profit: 66 },
  decision: "APPROVE",
  ai_reasoning: "Crude tanker owner with WTI at $103.",
  confidence: 0.8,
} as unknown as ReviewedAction;

function render(row: RowDecision | undefined, extra: Partial<{ dependent: boolean; fundCut: boolean; expanded: boolean }> = {}) {
  return renderToStaticMarkup(
    <ProposalRow
      r={fro}
      row={row}
      locked={false}
      dependent={extra.dependent ?? false}
      fundCut={extra.fundCut ?? false}
      expanded={extra.expanded ?? false}
      onToggleWhy={vi.fn()}
      dispatch={vi.fn()}
      phone
    />,
  );
}

describe("ProposalRow on a phone", () => {
  it("names the trade, its size and its dollar amount, without the @ shorthand", () => {
    const html = render(undefined);
    expect(html).toContain("FRO");
    expect(html).toContain("20,000 at $53.12");
    expect(html).toContain("$1,062,400");
  });

  it("offers Approve and Reject as labelled buttons and says Undecided in words", () => {
    const html = render(undefined);
    expect(html).toMatch(/<button[^>]*>Approve<\/button>/);
    expect(html).toMatch(/<button[^>]*>Reject<\/button>/);
    expect(html).toContain("Undecided");
    expect(html).not.toContain("— Undecided");
  });

  it("states the decision once made", () => {
    expect(render({ decision: "accept" })).toContain("Approved");
  });

  it("still asks for a reason when rejecting", () => {
    const html = render({ decision: "reject" });
    expect(html).toContain("Rejected");
    expect(html).toContain("THESIS WEAK");
  });

  it("offers Pass, which states itself as Passed and asks for no reason", () => {
    expect(render(undefined)).toMatch(/<button[^>]*>Pass<\/button>/);
    const html = render({ decision: "pass" });
    expect(html).toContain("Passed");
    expect(html).not.toContain("THESIS WEAK");
  });

  it("keeps the funding and size warnings, in sentence case", () => {
    expect(render({ decision: "reject" }, { fundCut: true })).toContain("Funding removed");
    expect(render({ decision: "accept" }, { dependent: true })).toContain("Size or constraint limit");
  });

  it("draws the stop-to-target bar from the proposal's own stop and target", () => {
    expect(render(undefined)).toContain("Stop −10.0%, target +24.2%");
  });
});
