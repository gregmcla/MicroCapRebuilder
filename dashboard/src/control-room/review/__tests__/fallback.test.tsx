import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { renderToStaticMarkup } from "react-dom/server";
import { expect, it, vi } from "vitest";
import ReviewView from "../ReviewView";

vi.mock("../../lib/hooks", () => ({
  useDeskState: () => ({}),
  useObligations: () => ({}),
  useOperatorDecisions: () => ({}),
  useOverview: () => ({}),
  useStatusVector: () => ({}),
  useFactorEfficacy: () => ({}),
  useDecisionsRecent: () => ({}),
  useLatestCall: () => ({}),
  usePending: () => ({
    data: {
      pending: true,
      trace_id: "timeout-run",
      ai_mode: "mechanical_fallback",
      approved: [],
      modified: [],
      vetoed: [],
      summary: {
        total_proposed: 0,
        approved: 0,
        modified: 0,
        vetoed: 0,
        can_execute: false,
      },
    },
  }),
  useDecisionTrace: () => ({
    data: {
      trace_id: "timeout-run",
      steps: [
        {
          step_name: "ai_allocator_fallback",
          reason: "APITimeoutError: Request timed out.",
        },
      ],
    },
  }),
}));

it("keeps the recorded PM failure visible when Trade Review has zero rows", () => {
  const html = renderToStaticMarkup(
    <QueryClientProvider client={new QueryClient()}>
      <ReviewView pid="fixture" mode="full" urlState={null} />
    </QueryClientProvider>,
  );
  expect(html).toContain("PM analysis unavailable");
  expect(html).toContain("APITimeoutError: Request timed out.");
  expect(html).toContain("This is not a PM decision to hold.");
  expect(html).not.toContain("Run Analyze to produce a batch");
});
