import { describe, expect, it } from "vitest";
import type { AnalyzeProgressDoc } from "../../../lib/api";
import type { PortfolioState } from "../../../lib/types";
import type { DecisionTraceDoc, PendingSlot } from "../../lib/types";
import {
  candidatesAt,
  fieldEvents,
  fieldProposals,
  mentionedTickers,
  mentionExcerpt,
  pmDecision,
  progressMatchesTrace,
  projectBook,
  stageNumber,
} from "../fieldModel";

const book = {
  cash: 200,
  positions: [{ ticker: "AAA", shares: 10, market_value: 800 }],
} as PortfolioState;
const trace: DecisionTraceDoc = {
  trace_id: "t",
  portfolio_id: "desk",
  started_at: "2026-09-06T12:00:00Z",
  steps: [
    {
      step_name: "watchlist_scoring",
      candidates: [
        { ticker: "AAA", score: 72 },
        { ticker: "NEW", score: 64 },
      ],
      total_scored: 2,
      started_at: "2026-09-06T12:00:02Z",
      duration_ms: 1000,
    },
    {
      step_name: "ai_allocator_parse",
      parsed_buys: [
        {
          _proposal_id: "b",
          ticker: "NEW",
          shares: 20,
          price: 10,
          reasoning: "The PM wants this.",
        },
        {
          _proposal_id: "x",
          ticker: "NEW",
          shares: 999,
          price: 10,
          reasoning: "Strong opportunity.",
        },
      ],
      parsed_sells: [
        { _proposal_id: "s", ticker: "AAA", shares: 2, price: 90 },
      ],
    },
    {
      step_name: "ai_allocator_validate",
      validations: [
        {
          proposal_id: "b",
          ticker: "NEW",
          action_type: "BUY",
          shares: 15,
          price: 10,
          accepted: true,
          modifications: ["shares 20 → 15"],
        },
        {
          proposal_id: "x",
          ticker: "NEW",
          action_type: "BUY",
          shares: 999,
          price: 10,
          accepted: false,
          rejection_reason: "Position-size limit",
        },
        {
          proposal_id: "s",
          ticker: "AAA",
          action_type: "SELL",
          shares: 2,
          price: 90,
          accepted: true,
        },
      ],
    },
  ],
};
const packet: PendingSlot = {
  pending: true,
  trace_id: "t",
  approved: [
    {
      original: {
        proposal_id: "s",
        ticker: "AAA",
        action_type: "SELL",
        shares: 2,
        price: 90,
        stop_loss: null,
        take_profit: null,
      },
      decision: "APPROVE",
      ai_reasoning: "Sell",
      confidence: 90,
    },
  ],
  modified: [
    {
      original: {
        proposal_id: "b",
        ticker: "NEW",
        action_type: "BUY",
        shares: 20,
        price: 10,
        stop_loss: null,
        take_profit: null,
      },
      modified_shares: 15,
      decision: "MODIFY",
      ai_reasoning: "Resize",
      confidence: 90,
    },
  ],
};

describe("Decision Field provenance", () => {
  it("only associates a retained progress window with its exact completed trace", () => {
    const p: AnalyzeProgressDoc = {
      status: "complete",
      stages: [{ name: "done", at_ms: 100, payload: { trace_id: "new" } }],
    };
    expect(progressMatchesTrace(p, "old")).toBe(false);
    expect(progressMatchesTrace(p, "new")).toBe(true);
    expect(progressMatchesTrace(p, null)).toBe(false);
  });
  it("does not populate an earlier event with a later candidate board", () => {
    const ev = fieldEvents({
      status: "running",
      stages: [
        { name: "scan_started", at_ms: 0, payload: {} },
        {
          name: "scored",
          at_ms: 1000,
          payload: { candidates: 2, cast: [{ t: "AAA", s: 80 }, { t: "NEW" }] },
        },
      ],
    });
    expect(candidatesAt(ev.slice(0, 1))).toEqual([]);
    expect(candidatesAt(ev)[1]).toEqual({
      ticker: "NEW",
      score: null,
      sector: "",
      move: null,
    });
  });
  it("reads a candidate's real move from the cast", () => {
    const ev = fieldEvents({
      status: "running",
      stages: [{ name: "scored", at_ms: 1, payload: { cast: [{ t: "AAA", s: 80, m5: -3.1 }, { t: "BBB", s: 70, m5: null }] } }],
    });
    expect(candidatesAt(ev).map((c) => c.move)).toEqual([-3.1, null]);
  });
  it("preserves a zero candidate board rather than using discovery's older list", () => {
    const ev = fieldEvents({
      status: "running",
      stages: [
        {
          name: "scan_scored",
          at_ms: 1,
          payload: { candidate_symbols: [{ ticker: "OLD", score: 50 }] },
        },
        { name: "scored", at_ms: 2, payload: { candidates: 0, cast: [] } },
      ],
    });
    expect(candidatesAt(ev)).toEqual([]);
    expect(stageNumber(ev, "candidates")).toBe(0);
    expect(stageNumber(ev, "universe")).toBeNull();
  });
  it("replays actual trace step completion times without synthesized scan stages", () => {
    const ev = fieldEvents(undefined, trace);
    expect(ev).toHaveLength(3);
    expect(ev[0].atMs).toBe(3000);
    expect(ev[1].atMs).toBeNull();
    expect(candidatesAt(ev).map((c) => c.ticker)).toEqual(["AAA", "NEW"]);
  });
  it("keeps same-ticker proposals separate by ID and uses the validator's rejection reason", () => {
    const proposals = fieldProposals(trace, packet);
    expect(proposals).toHaveLength(3);
    const rejection = proposals.find((p) => p.id === "x")!;
    expect(rejection.status).toBe("rejected");
    expect(rejection.validation).toBe("Position-size limit");
    expect(rejection.rationale).toBe("Strong opportunity.");
    expect(rejection.inPacket).toBe(false);
    expect(proposals.find((p) => p.id === "b")?.shares).toBe(15);
  });
  it("does not claim an unvalidated raw proposal passed", () => {
    const p = fieldProposals({ ...trace, steps: trace.steps?.slice(0, 2) });
    expect(p.every((r) => r.status === "unverified")).toBe(true);
  });
  it("never treats a cleared packet as pending", () => {
    expect(fieldProposals(undefined, { ...packet, pending: false })).toEqual(
      [],
    );
  });
  it("finds exact ticker mentions, including dotted tickers, without substring matches", () => {
    expect(
      mentionedTickers("ABC and BRK.B, not BRK.A. $AAA looks good.", [
        "AB",
        "ABC",
        "BRK",
        "BRK.B",
        "AAA",
      ]),
    ).toEqual(["ABC", "BRK.B", "AAA"]);
    expect(mentionExcerpt("ABC BRK.A", "AB")).toBeNull();
    expect(mentionExcerpt("ABC BRK.B has evidence.", "BRK.B")).toContain(
      "BRK.B has evidence.",
    );
  });
});

describe("Indicative pending-book projection", () => {
  it("conserves marked equity, sells before buys, excludes rejections, and respects resized shares", () => {
    const p = projectBook(book, fieldProposals(trace, packet), true);
    expect(p.available).toBe(true);
    expect(p.rows.find((r) => r.ticker === "AAA")?.proposed).toBe(640);
    expect(p.rows.find((r) => r.ticker === "NEW")?.proposed).toBe(150);
    expect(p.rows.find((r) => r.ticker === "CASH")?.proposed).toBe(210);
    expect(p.rows.reduce((s, r) => s + r.proposed, 0)).toBe(1000);
    expect(book.cash).toBe(200);
    expect(book.positions[0].market_value).toBe(800);
  });
  it("does not apply old recorded proposals to the current book", () => {
    const p = projectBook(book, fieldProposals(trace), false);
    expect(p.available).toBe(false);
    expect(p.rows.every((r) => r.current === r.proposed)).toBe(true);
  });
  it("disables the preview when the current book no longer covers a sell", () => {
    const proposals = fieldProposals(trace, packet).map((p) =>
      p.id === "s" ? { ...p, shares: 11 } : p,
    );
    const p = projectBook(book, proposals, true);
    expect(p.available).toBe(false);
    expect(p.reason).toContain("no longer covers");
    expect(p.rows.every((r) => r.current === r.proposed)).toBe(true);
  });
  it("does not render negative cash as a valid allocation", () => {
    const p = projectBook(
      book,
      fieldProposals(trace, packet).map((p) =>
        p.id === "b" ? { ...p, shares: 900 } : p,
      ),
      true,
    );
    expect(p.available).toBe(false);
  });
  it("does not replace a zero modified quantity with the original", () => {
    const copy = {
      ...packet,
      modified: packet.modified?.map((p) => ({ ...p, modified_shares: 0 })),
    };
    expect(fieldProposals(trace, copy).find((p) => p.id === "b")?.shares).toBe(
      0,
    );
  });
  it("treats a no-action packet as an unchanged, inspectable book", () => {
    const p = projectBook(book, [], true);
    expect(p.available).toBe(true);
    expect(p.rows.every((r) => r.current === r.proposed)).toBe(true);
  });
});

describe("pmDecision", () => {
  const call = (raw_response: string): DecisionTraceDoc => ({
    trace_id: "t",
    portfolio_id: "desk",
    steps: [{ step_name: "ai_allocator_call", raw_response }],
  });
  it("reads the thesis and notes the PM wrote, not the provider summary", () => {
    const d = pmDecision(
      call(
        "```json\n" +
          JSON.stringify({
            portfolio_thesis: "  Deploy cash into two tankers.  ",
            decision_notes: [
              { subject: "Concentration", hypothesis: "Both ride crude.", watch_condition: "Crude", invalidation: "Crude below $80" },
              { subject: "", hypothesis: "" },
            ],
          }) +
          "\n```",
      ),
      undefined,
      [],
    );
    expect(d.thesis).toBe("Deploy cash into two tankers.");
    expect(d.notes).toEqual([
      { subject: "Concentration", hypothesis: "Both ride crude.", watch: "Crude", invalidation: "Crude below $80" },
    ]);
  });
  it("falls back to the packet thesis, then the pm_decided preview", () => {
    const decided = fieldEvents({
      status: "running",
      stages: [{ name: "pm_decided", at_ms: 1, payload: { thesis: "Preview thesis." } }],
    } as AnalyzeProgressDoc);
    expect(pmDecision(call("not json"), { portfolio_thesis: "Packet thesis." } as PendingSlot, decided).thesis).toBe("Packet thesis.");
    expect(pmDecision(undefined, undefined, decided)).toEqual({ thesis: "Preview thesis.", notes: [] });
    expect(pmDecision(call("{broken"), undefined, [])).toEqual({ thesis: "", notes: [] });
  });
});
