import { describe, expect, it } from "vitest";
import type { AnalyzeProgressDoc } from "../../../../lib/api";
import type { DecisionTraceDoc } from "../../../lib/types";
import agentic from "../__fixtures__/agentic.json";
import catalyst from "../__fixtures__/catalyst.json";
import maxDoc from "../__fixtures__/max.json";
import maxTrace from "../__fixtures__/max-trace.json";
import max2 from "../__fixtures__/max2.json";
import stranger from "../__fixtures__/stranger.json";
import { buildRun, frameAt, LiveClock, namedTickers, parsePlanText, planRisk, replayClock, speedAt, type LensRun } from "../lensModel";

const doc = (d: unknown) => d as AnalyzeProgressDoc;
const max = () => buildRun(doc(maxDoc), maxTrace as unknown as DecisionTraceDoc);
const END = (run: LensRun) => replayClock(run).end;

describe("buildRun with real runs", () => {
  it("MAX gives depth 50 and picks ranked 6 to 47", () => {
    const run = max();
    expect(run.depth).toBe(50);
    expect(run.candidates).toBe(497);
    expect(run.trades).toHaveLength(7);
    const ranks = run.trades.map((t) => t.rank as number);
    expect(Math.min(...ranks)).toBe(6);
    expect(Math.max(...ranks)).toBe(47);
    expect(run.trades.every((t) => t.side === "buy" && t.state === "passed")).toBe(true);
    expect(run.facts.FRO.ind).toBe("Oil & Gas Midstream");
    expect(run.macro).toContainEqual(["VIX", "19.45"]);
  });

  it("MAX2 gives two sells and flags BRZE", () => {
    const run = buildRun(doc(max2));
    expect(run.trades.filter((t) => t.side === "sell")).toHaveLength(2);
    expect(run.flagged).toEqual(["BRZE"]);
    expect(run.held).toContain("BRZE");
  });

  it("Catalyst reports scanning before the scan has scored", () => {
    const run = buildRun(doc(catalyst));
    expect(frameAt(run, 10).title).toBe("Scanning the market");
  });

  it("Stranger holds nothing", () => {
    expect(buildRun(doc(stranger)).held).toEqual([]);
  });

  it("every recorded run plays to a finished frame", () => {
    for (const d of [maxDoc, max2, agentic, catalyst, stranger]) {
      const run = buildRun(doc(d));
      const f = frameAt(run, END(run));
      expect(f.stage).toBe("review");
      expect(f.title).toMatch(/ready for you|No trades/);
    }
  });
});

describe("reading the frames", () => {
  it("walks MAX through its titles in order", () => {
    const run = max();
    const clock = replayClock(run);
    expect(frameAt(run, clock.scored + 1).title).toBe("497 made the board");
    expect(frameAt(run, clock.t0 - 1).title).toBe("The top 50 of 497 go into the PM’s brief");
    expect(frameAt(run, clock.t0 + 0.1).title).toBe("The PM is thinking");
    expect(frameAt(run, clock.planAt(0) + 0.1).title).toBe("The PM is choosing");
    expect(frameAt(run, clock.decided + 1).title).toBe("Checking every trade against the limits");
    expect(frameAt(run, clock.done + 0.1).title).toBe("Results from the limits");
    expect(frameAt(run, clock.end).title).toBe("7 trades ready for you");
  });

  it("names the Portfolio Manager in Title Case and proposes without naming a count of names", () => {
    const run = max();
    const f = frameAt(run, END(run));
    const pm = f.pipeline.find((c) => c.name === "Portfolio Manager")!;
    expect(pm.value).toBe("7");
    expect(pm.unit).toBe("proposed");
  });

  it("never states a result before it has shown", () => {
    const run = max();
    const clock = replayClock(run);
    expect(frameAt(run, clock.passAt(1)).caption.text).not.toMatch(/All 7|passed/);
  });

  it("finishes each reason by half its beat", () => {
    const run = max();
    const clock = replayClock(run);
    const a = clock.planAt(0),
      b = clock.planAt(1);
    const f = frameAt(run, a + (b - a) * 0.55);
    expect(f.caption.caret).toBe(false);
    expect(f.caption.text).toBe(run.trades[0].reason);
  });

  it("gives each pick at least 4.5 seconds in replay", () => {
    const run = max();
    const clock = replayClock(run);
    for (let i = 0; i + 1 < run.trades.length; i++) {
      const gap = clock.planAt(i + 1) - clock.planAt(i);
      expect(gap / speedAt(run, clock.planAt(i) + 0.01, clock)).toBeGreaterThanOrEqual(4.49);
    }
  });

  it("adds the plan risk up across buys only", () => {
    expect(planRisk(max().trades)).toEqual({ down: -582680, up: 1320820 });
  });
});

const synth = (over: Partial<AnalyzeProgressDoc> = {}, extra: AnalyzeProgressDoc["stages"] = []): AnalyzeProgressDoc => ({
  status: "complete",
  started_at: "2026-11-05T15:00:00.000Z",
  elapsed_ms: 100000,
  thinking: "",
  stages: [
    { name: "books_loaded", at_ms: 1000, payload: { cash: 1000, equity: 1000, held: [] } },
    { name: "scored", at_ms: 5000, payload: { candidates: 3, cast: [{ t: "AAA", s: 90, sec: "Technology" }, { t: "BBB", s: 80, sec: "Energy" }, { t: "RS", s: 70, sec: "Energy" }] } },
    { name: "pm_reading", at_ms: 10000, payload: { candidates: 3, model: "claude-opus-4-8", prompt_chars: 100 } },
    { name: "pm_decided", at_ms: 20000, payload: { thesis: "Hold cash." } },
    ...extra,
    { name: "done", at_ms: 30000, payload: { proposed: 0, approved: 0, actions: [] } },
  ],
  ...over,
});

describe("cases the recorded runs never had", () => {
  it("a run with no trades says so", () => {
    const run = buildRun(synth());
    expect(frameAt(run, replayClock(run).end).title).toBe("No trades this run");
  });

  it("a rejected trade stays rejected and adds nothing to cash", () => {
    const planned = JSON.stringify({ allocation_plan: [{ ticker: "AAA", shares: 10, price: 10, stop_loss: 9, take_profit: 12, reasoning: "Good." }], sells: [], portfolio_thesis: "T.", decision_notes: [] });
    const run = buildRun(synth({ plan_text: planned }));
    expect(run.trades[0].state).toBe("rejected");
    const f = frameAt(run, replayClock(run).end);
    expect(f.cash).toBe(1000);
    expect(f.invested).toBe(0);
  });

  it("uses a rejected trade's real reason when the packet has one", () => {
    const planned = JSON.stringify({ allocation_plan: [{ ticker: "AAA", shares: 10, price: 10, reasoning: "Good." }], sells: [], portfolio_thesis: "T.", decision_notes: [] });
    const packet = { vetoed: [{ original: { ticker: "AAA" }, decision: "VETO", ai_reasoning: "Over the position limit", confidence: 1 }] };
    const run = buildRun(synth({ plan_text: planned }), undefined, packet as never);
    expect(run.trades[0].rejection).toBe("Over the position limit");
  });

  it("a modified trade uses its modified shares", () => {
    const planned = JSON.stringify({ allocation_plan: [{ ticker: "AAA", shares: 10, price: 10, reasoning: "Good." }], sells: [], portfolio_thesis: "T.", decision_notes: [] });
    const d = synth({ plan_text: planned });
    d.stages![d.stages!.length - 1].payload.actions = [{ ticker: "AAA", type: "BUY", shares: 4, price: 10, bucket: "modified" }];
    const run = buildRun(d);
    expect(run.trades[0].state).toBe("modified");
    expect(run.trades[0].shares).toBe(4);
    expect(frameAt(run, replayClock(run).end).cash).toBe(960);
  });

  it("a failed or orphaned run gives a stopped title", () => {
    for (const d of [synth({ status: "failed", error: "boom" } as never), synth({ status: "running", orphaned: true })]) {
      const run = buildRun(d);
      const f = frameAt(run, 12);
      expect(f.stopped).toBe(true);
      expect(f.title).toBe("This run stopped");
    }
  });

  it("a document opened mid-run gives the same frame as one built by polling", () => {
    const planned = '{"allocation_plan":[{"ticker":"AAA","shares":10,"price":10,"stop_loss":9,"take_profit":12,"reasoning":"Good pick.';
    const early = synth({ status: "running", thinking: "", elapsed_ms: 11000, stages: synth().stages!.slice(0, 3) });
    const late = synth({ status: "running", thinking: "Looking at AAA and BBB here.", plan_text: planned, elapsed_ms: 15000, stages: synth().stages!.slice(0, 3) });

    const polled = new LiveClock();
    polled.observe(buildRun(early), 11);
    const polledRun = buildRun(late);
    polled.observe(polledRun, 15);

    const opened = new LiveClock();
    const openedRun = buildRun(late);
    opened.observe(openedRun, 15);

    // Long enough for the polling clock's queued beats to have played.
    const a = frameAt(polledRun, 40, polled);
    const b = frameAt(openedRun, 40, opened);
    expect(a.namedCount).toBe(b.namedCount);
    expect(a.pipeline).toEqual(b.pipeline);
    expect(a.title).toBe(b.title);
  });

  it("opening mid-run shows the true state at once, with no replay", () => {
    const planned = '{"allocation_plan":[{"ticker":"AAA","shares":10,"price":10,"stop_loss":9,"take_profit":12,"reasoning":"Good."}]';
    const run = buildRun(synth({ status: "running", plan_text: planned, elapsed_ms: 15000, stages: synth().stages!.slice(0, 3) }));
    const clock = new LiveClock();
    clock.observe(run, 15);
    expect(frameAt(run, 15, clock).cash).toBe(900);
  });
});

describe("runs that skip stages", () => {
  const noScores = (over: Partial<AnalyzeProgressDoc> = {}) => {
    const d = synth(over);
    const scored = d.stages!.find((x) => x.name === "scored")!;
    scored.payload = { candidates: 0, cast: [] };
    return d;
  };

  it("does not say All 0 on a Sells Only run", () => {
    const run = buildRun(noScores({ mode: "sells_only" }));
    const clock = replayClock(run);
    const f = frameAt(run, clock.t0 - 1);
    expect(f.title).toBe("No new stocks in this run");
    expect(f.caption.text).toBe("The PM reviews only what this desk already holds.");
  });

  it("finishes a run that never reached the PM", () => {
    const d = synth();
    d.stages = d.stages!.filter((x) => x.name !== "pm_reading" && x.name !== "pm_decided");
    d.stages[d.stages.length - 1].payload.actions = [{ ticker: "AAA", type: "SELL", shares: 10, price: 10, bucket: "approved" }];
    const run = buildRun(d);
    const clock = replayClock(run);
    const f = frameAt(run, clock.end, clock);
    expect(f.stage).toBe("review");
    expect(f.title).toBe("1 trade ready for you");
    expect(f.cash).toBe(1100);
    expect(Number.isFinite(speedAt(run, 1, clock))).toBe(true);
  });
});

describe("returning to the tab", () => {
  it("shows what arrived while hidden with no replay", () => {
    const planned = '{"allocation_plan":[{"ticker":"AAA","shares":10,"price":10,"stop_loss":9,"take_profit":12,"reasoning":"Good."}]';
    const base = synth().stages!.slice(0, 3);
    const clock = new LiveClock();
    clock.observe(buildRun(synth({ status: "running", elapsed_ms: 11000, stages: base })), 11);
    clock.skipQueue();
    const run = buildRun(synth({ status: "running", plan_text: planned, elapsed_ms: 60000, stages: base }));
    clock.observe(run, 60);
    expect(frameAt(run, 60, clock).cash).toBe(900);
  });
});

describe("name matching", () => {
  const keep = new Set(["AAA", "RS", "AI", "VIX"]);
  it("never names words that look like tickers", () => {
    expect(namedTickers("AI and ROE with VIX on AAA", keep, new Set())).toEqual([["AAA", expect.any(Number)]]);
  });
  it("counts RS only if it is in the brief or a trade", () => {
    expect(namedTickers("RS looks fine", new Set(["AAA"]), new Set())).toEqual([]);
    expect(namedTickers("RS looks fine", new Set(["RS"]), new Set())).toEqual([["RS", 0]]);
  });
});

describe("parsePlanText", () => {
  it("reads a plan part way through being written", () => {
    const p = parsePlanText('{"allocation_plan":[{"ticker":"FRO","shares":20000,"price":53.12,"stop_loss":47.8,"take_profit":66,"reasoning":"Crude tanker owner"},{"ticker":"HAF');
    expect(p.trades).toHaveLength(1);
    expect(p.trades[0]).toMatchObject({ ticker: "FRO", shares: 20000, side: "buy", reasonFull: "Crude tanker owner" });
  });
  it("tells sells from buys", () => {
    const p = parsePlanText('{"allocation_plan":[],"sells":[{"ticker":"SM","reasoning":"Lagging."}],"portfolio_thesis":"Rotate.');
    expect(p.trades[0]).toMatchObject({ ticker: "SM", side: "sell" });
    expect(p.thesis).toBe("Rotate.");
  });
  it("copes with nothing", () => {
    expect(parsePlanText("").trades).toEqual([]);
  });
});
