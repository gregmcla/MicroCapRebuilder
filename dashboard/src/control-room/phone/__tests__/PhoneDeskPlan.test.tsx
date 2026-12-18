import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";
import type { PortfolioState, PortfolioSummary } from "../../../lib/types";
import { PhoneDeskView } from "../PhoneDesk";

const summary = { id: "max", name: "MAX", equity: 1, total_return_pct: 0, num_positions: 0, sparkline: [], status: "active" } as unknown as PortfolioSummary;
const state = { positions: [], snapshots: [], spx_return_pct: null } as unknown as PortfolioState;
const view = (planWaiting?: boolean) =>
  renderToStaticMarkup(
    <PhoneDeskView pid="max" summary={summary} state={state} obligations={[]} journal={null} marketOpen={false} planWaiting={planWaiting} />,
  );

describe("PhoneDeskView plan line", () => {
  it("says a plan is waiting, with no actions", () => {
    const html = view(true);
    expect(html).toContain("A plan is waiting for the next Analyze.");
    expect(html).not.toContain("Withdraw");
  });

  it("says nothing without a waiting plan", () => {
    expect(view(false)).not.toContain("plan is waiting");
    expect(view()).not.toContain("phone-needs");
  });
});
