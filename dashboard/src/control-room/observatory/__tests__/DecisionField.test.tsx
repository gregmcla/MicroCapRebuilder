import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";
import DecisionField from "../DecisionField";
import { fixtureProps, fixtureTrace } from "./fieldFixtures";

describe("Decision Field read-only presentation", () => {
  it("surfaces a zero-proposal PM failure instead of a successful hold", () => {
    const props = fixtureProps(7);
    props.packet = {
      pending: true,
      ai_mode: "mechanical_fallback",
      trace_id: "fixture-trace",
      summary: {
        total_proposed: 0,
        approved: 0,
        modified: 0,
        vetoed: 0,
        can_execute: false,
      },
    };
    props.progress = {
      status: "complete",
      output_chars: 0,
      thinking: "",
      stages: [
        { name: "pm_reading", at_ms: 100, payload: {} },
        {
          name: "done",
          at_ms: 200,
          payload: { ai_mode: "mechanical_fallback", proposed: 0 },
        },
      ],
    };
    props.trace = {
      ...fixtureTrace,
      final_summary: { total_proposed: 0 },
      steps: [
        {
          step_name: "ai_allocator_fallback",
          reason: "APITimeoutError: Request timed out.",
        },
      ],
    };
    const html = renderToStaticMarkup(<DecisionField {...props} />);
    expect(html).toContain("PM analysis unavailable");
    expect(html).toContain("APITimeoutError: Request timed out.");
    expect(html).toContain("This is not a PM decision to hold.");
    expect(html).not.toContain("Hold decision recorded");
    expect(html).not.toContain("Decision formed");
    props.trace = undefined;
    expect(renderToStaticMarkup(<DecisionField {...props} />)).toContain(
      "PM analysis unavailable",
    );
  });
  it("keeps the complete packet on screen with an explicit review link and allocation control", () => {
    const html = renderToStaticMarkup(<DecisionField {...fixtureProps(7)} />);
    expect(html).toContain("Decision ready for review");
    expect(html).toContain("Compare current and proposed allocation");
    expect(html).toContain('href="#/review/fixture"');
    expect(html).toContain("Replay events");
    expect(html).not.toContain("OPENING TRADE REVIEW");
  });
  it("hides the final packet while the PM is still running even if a caller supplies one", () => {
    const html = renderToStaticMarkup(
      <DecisionField
        {...fixtureProps(7)}
        {...fixtureProps(5)}
        packet={fixtureProps(7).packet}
        trace={fixtureTrace}
      />,
    );
    expect(html).not.toContain("Review 1 proposal");
    expect(html).not.toContain("Compare current and proposed allocation");
    expect(html).not.toContain("VALIDATOR RECORD");
    expect(html).toContain("Analysis in progress");
  });
  it("labels a zero-action trace as a hold rather than an unresolved wait", () => {
    const props = fixtureProps(7);
    props.packet = undefined;
    props.trace = {
      ...fixtureTrace,
      final_summary: { total_proposed: 0 },
      steps: [{ step_name: "ai_allocator_validate", validations: [] }],
    };
    props.progress = {
      status: "complete",
      stages: [
        {
          name: "done",
          at_ms: 10,
          payload: { proposed: 0, trace_id: "fixture-trace" },
        },
      ],
    };
    const html = renderToStaticMarkup(<DecisionField {...props} />);
    expect(html).toContain("Hold decision recorded");
    expect(html).not.toContain("Review 1 proposal");
  });
  it("does not display unknown validation as zero validated and zero rejected while loading", () => {
    const html = renderToStaticMarkup(
      <DecisionField
        {...fixtureProps(7)}
        packet={undefined}
        trace={undefined}
        sealing
      />,
    );
    expect(html).toContain("Resolving the decision packet");
    expect(html).not.toContain("0 / 0");
  });
  it("does not claim a historical portfolio reconstruction", () => {
    const html = renderToStaticMarkup(
      <DecisionField {...fixtureProps(7)} packet={undefined} />,
    );
    expect(html).toContain("Current holdings are reference only");
    expect(html).not.toContain("Compare current and proposed allocation");
  });
});
