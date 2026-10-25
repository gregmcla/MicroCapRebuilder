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
  it("features the PM's written decision in a permanent column, not a drawer", () => {
    const html = renderToStaticMarkup(<DecisionField {...fixtureProps(7)} />);
    expect(html).toContain("The PM’s decision");
    expect(html).toContain(
      "Sample thesis: add ALFA on its dated catalyst and keep the current book.",
    );
    expect(html).toContain("Sample catalyst rationale for ALFA.");
    expect(html).toContain("Sample concentration note");
    expect(html).toContain("Review and commit 1 trade");
    expect(html).toContain("How it got there");
    expect(html).not.toContain("df-inspector");
    expect(html).not.toContain("Inspect evidence");
    expect(html).not.toContain("Event log");
    expect(html).not.toContain("Explore securities");
  });
  it("shows the decision even when the provider's thinking summary is short (MAX, 2026-10-24)", () => {
    const props = fixtureProps(7);
    props.progress = { ...props.progress!, thinking: "Short provider summary." };
    const html = renderToStaticMarkup(<DecisionField {...props} />);
    const thesis = html.indexOf("Sample thesis: add ALFA");
    const how = html.indexOf("How it got there");
    expect(thesis).toBeGreaterThan(-1);
    expect(how).toBeGreaterThan(thesis);
    expect(html.indexOf("Short provider summary.")).toBeGreaterThan(how);
  });
  it("streams the PM's thinking in the column while it works", () => {
    const html = renderToStaticMarkup(<DecisionField {...fixtureProps(5)} />);
    expect(html).toContain("The PM is thinking");
    expect(html).toContain("before proposing an allocation.");
    // Tickers in the PM's text open their card.
    expect(html).toContain('class="pm-ticker">ALFA</button> with ');
    expect(html).toContain("Analysis in progress");
    expect(html).not.toContain("Review and commit");
  });
  it("names the proposals under validation before results exist", () => {
    const html = renderToStaticMarkup(<DecisionField {...fixtureProps(6)} />);
    expect(html).toContain("validating 2 proposal");
    expect(html).toContain("BUY ALFA");
    expect(html).not.toContain("Validated</span>");
  });
  it("shows what the PM will receive before it starts", () => {
    const html = renderToStaticMarkup(<DecisionField {...fixtureProps(4)} />);
    expect(html).toContain("What the PM will receive");
    expect(html).toContain("names sent forward for the PM");
    expect(html).toContain(">ALFA</b>");
  });
  it("reads a zero-action run as the PM holding", () => {
    const props = fixtureProps(7);
    props.packet = undefined;
    props.trace = {
      ...fixtureTrace,
      final_summary: { total_proposed: 0 },
      steps: [{ step_name: "ai_allocator_validate", validations: [] }],
    };
    props.progress = {
      status: "complete",
      stages: [{ name: "done", at_ms: 10, payload: { proposed: 0 } }],
    };
    const html = renderToStaticMarkup(<DecisionField {...props} />);
    expect(html).toContain("The PM held");
    expect(html).toContain("No trades proposed.");
  });
});

