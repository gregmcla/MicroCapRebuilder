import { renderToStaticMarkup } from "react-dom/server";
import { expect, it } from "vitest";
import FeasibilityDetails from "../FeasibilityDetails";
import type { PreviewResult } from "../../lib/types";

const preview: PreviewResult = {
  feasible: false, cash_now: 109745.73, proceeds: 93870, cost: 93771.71,
  cash_after: 114031.39, shortfall: 0, dependent_buys: ["GRAL"],
  constraint_source: "portfolio_constraints.evaluate", prices: "decision_time",
  trace_id: "fixture", mode: "full",
  decisions: [{ proposal_id: "gral", ticker: "GRAL", action_type: "BUY",
    requested_shares: 739, authorized_shares: 706, outcome: "RESIZE",
    reason_codes: ["MAX_INVESTED_PCT"] }],
};

it("explains an exposure resize without inventing a cash shortfall or rejected sell", () => {
  const html = renderToStaticMarkup(<FeasibilityDetails preview={preview} />);
  expect(html).toContain("739 shares requested; 706 permitted");
  expect(html).toContain("maximum invested percentage");
  expect(html).not.toContain("rejected");
  expect(html).not.toContain("exceed available cash");
});

it("uses the pre-resize shortfall rather than post-resize cash", () => {
  const html = renderToStaticMarkup(<FeasibilityDetails preview={{ ...preview, shortfall: 500, cash_after: 100 }} />);
  expect(html).toContain("by $500");
});
