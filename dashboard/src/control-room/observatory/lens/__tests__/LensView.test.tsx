import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";
import type { AnalyzeProgressDoc } from "../../../../lib/api";
import type { DecisionTraceDoc, PendingSlot } from "../../../lib/types";
import maxDoc from "../__fixtures__/max.json";
import maxTrace from "../__fixtures__/max-trace.json";
import LensPhone from "../LensPhone";
import LensView, { type LensViewProps } from "../LensView";
import { lensCues } from "../lensSound";
import { buildRun, replayClock } from "../lensModel";

const doc = maxDoc as unknown as AnalyzeProgressDoc;
const trace = maxTrace as unknown as DecisionTraceDoc;
const base: LensViewProps = { pid: "max", name: "MAX", mode: "full", progress: doc, trace, running: false, waiting: false, sealing: false, failed: false };
const view = (over: Partial<LensViewProps> = {}) => renderToStaticMarkup(<LensView {...base} {...over} />);
const phone = (over: Partial<LensViewProps> = {}) => renderToStaticMarkup(<LensPhone {...base} {...over} />);
const partial = (over: Partial<AnalyzeProgressDoc>): AnalyzeProgressDoc => ({ ...doc, stages: doc.stages!.slice(0, 5), ...over });

describe("LensView", () => {
  it("opens a recorded run at its end with Replay and the Title Case Portfolio Manager", () => {
    const html = view();
    expect(html).toContain("7 trades ready for you");
    expect(html).toContain("Replay");
    expect(html).toContain("Portfolio Manager");
  });

  it("offers Trade Review only with the matching packet", () => {
    expect(view()).not.toContain("Open Trade Review");
    expect(view({ packet: { trace_id: "x", approved: [] } as unknown as PendingSlot })).toContain("Open Trade Review");
  });

  it("shows a failed run as stopped, with a way to what was retained", () => {
    const html = view({ progress: partial({ status: "failed" }), failed: true, trace: undefined });
    expect(html).toContain("This run stopped");
    expect(html).toContain("See What Was Retained");
    expect(html).toContain("Stopped");
  });

  it("says plainly when the connection is lost, in a live run", () => {
    const html = view({ progress: partial({ status: "running" }), running: true, trace: undefined, connectionError: "Network down" });
    expect(html).toContain("Connection lost");
    expect(html).toContain("Network down");
  });

  it("shows a live run with no scrubber", () => {
    const html = view({ progress: partial({ status: "running", elapsed_ms: 425000 }), running: true, trace: undefined });
    expect(html).toContain("The PM is thinking");
    expect(html).not.toContain('type="range"');
    expect(html).toContain("Live");
  });

  it("still shows the fallback notice", () => {
    const fallbackTrace = { ...trace, steps: [...(trace.steps ?? []), { step_name: "ai_allocator_fallback" }] } as DecisionTraceDoc;
    expect(view({ trace: fallbackTrace })).toContain("PM analysis unavailable");
  });

  it("keeps a way back to the older view", () => {
    expect(view()).toContain("view=field");
  });
});

describe("LensPhone", () => {
  it("shows the title, funnel, caption and trades with no canvas", () => {
    const html = phone();
    expect(html).toContain("7 trades ready for you");
    expect(html).toContain("Portfolio Manager");
    expect(html).toContain("Buy FRO");
    expect(html).not.toContain("<canvas");
    expect(html).not.toContain("Hover");
  });
});

describe("lensCues", () => {
  it("has no sound longer than a moment, so silence sits between events", () => {
    const run = buildRun(doc, trace);
    const cues = lensCues(run, replayClock(run));
    expect(cues.length).toBeGreaterThan(10);
    for (const cue of cues) for (const [, dur] of cue.notes) expect(dur).toBeLessThanOrEqual(0.8);
  });
});
