import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { renderToStaticMarkup } from "react-dom/server";
import { beforeEach, expect, it, vi } from "vitest";
import ReviewView from "../ReviewView";

// The latest full Analyze, as /decisions/latest-call reports it.
let latest: { trace_id: string; thesis: string } = { trace_id: "", thesis: "" };

vi.mock("../../lib/hooks", () => ({
  useDeskState: () => ({}),
  useObligations: () => ({}),
  useOperatorDecisions: () => ({}),
  useOverview: () => ({ data: { session_status: "after_hours", execution_window: { allowed: true } } }),
  useStatusVector: () => ({}),
  useFactorEfficacy: () => ({}),
  useDecisionsRecent: () => ({}),
  useLatestCall: () => ({ data: latest }),
  useDecisionTrace: () => ({}),
  usePending: () => ({
    data: {
      pending: true,
      trace_id: "batch-run",
      ai_mode: "openai",
      approved: [
        {
          original: { proposal_id: "p1", ticker: "AVPT", action_type: "BUY", shares: 4000, price: 16.71, stop_loss: 15.2, take_profit: 21 },
          decision: "APPROVE",
          ai_reasoning: "",
          confidence: 1,
        },
      ],
      modified: [],
      vetoed: [],
    },
  }),
}));

const render = () =>
  renderToStaticMarkup(
    <QueryClientProvider client={new QueryClient()}>
      <ReviewView pid="fixture" mode="full" urlState={null} />
    </QueryClientProvider>,
  );

beforeEach(() => {
  latest = { trace_id: "", thesis: "" };
});

it("shows the PM's thesis written for the batch under review", () => {
  latest = { trace_id: "batch-run", thesis: "Hold most of the sale proceeds as cash." };
  const html = render();
  expect(html).toContain("PM&#x27;s thesis");
  expect(html).toContain("Hold most of the sale proceeds as cash.");
});

it("never shows another run's thesis above these trades", () => {
  latest = { trace_id: "newer-run", thesis: "A different run's view." };
  const html = render();
  expect(html).not.toContain("A different run&#x27;s view.");
  expect(html).not.toContain("PM&#x27;s thesis");
});

it("puts the session on one line with its fill rules behind it", () => {
  const html = render();
  expect(html).toContain("<summary>After hours execution available</summary>");
  expect(html).toContain("<details");
});

it("offers Pass on every line and Discard Run for the whole batch, with no confirm showing yet", () => {
  const html = render();
  expect(html).toMatch(/<button[^>]*>Pass<\/button>/);
  expect(html).toMatch(/<button[^>]*>Discard Run<\/button>/);
  expect(html).not.toContain("Discard this whole run?");
});
