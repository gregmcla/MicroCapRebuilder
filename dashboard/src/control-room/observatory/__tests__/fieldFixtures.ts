/** Entirely synthetic presentation fixtures. Never imported by an operator route. */
import type { AnalyzeProgressDoc, AnalyzeStage } from "../../../lib/api";
import type { PortfolioState } from "../../../lib/types";
import type { DecisionTraceDoc, PendingSlot } from "../../lib/types";
import type { DecisionFieldProps } from "../DecisionField";

export const fixtureBook = {
  cash: 18000,
  total_equity: 100000,
  positions: [
    { ticker: "HOLD-A", shares: 270, market_value: 27000 },
    { ticker: "HOLD-B", shares: 220, market_value: 22000 },
    { ticker: "HOLD-C", shares: 190, market_value: 19000 },
    { ticker: "HOLD-D", shares: 140, market_value: 14000 },
  ],
} as PortfolioState;
export const fixtureStages: AnalyzeStage[] = [
  {
    name: "books_loaded",
    at_ms: 1500,
    payload: {
      positions: 4,
      equity: 100000,
      cash: 18000,
      held: ["HOLD-A", "HOLD-B", "HOLD-C", "HOLD-D"],
    },
  },
  {
    name: "scan_started",
    at_ms: 2000,
    payload: { reason: "Fixture watchlist refresh." },
  },
  { name: "scan_universe", at_ms: 4000, payload: { tickers: 2400 } },
  {
    name: "scan_prefiltered",
    at_ms: 12000,
    payload: { universe: 2400, survivors: 680 },
  },
  {
    name: "scored",
    at_ms: 45000,
    payload: {
      candidates: 16,
      cast: Array.from({ length: 16 }, (_, i) => ({
        t: [
          "ALFA",
          "BRVO",
          "CRWN",
          "DLTA",
          "ECHO",
          "FLNT",
          "GOLF",
          "HTEL",
          "INDI",
          "JULT",
          "KILO",
          "LIMA",
          "MIKE",
          "NOVA",
          "OSCR",
          "PAPA",
        ][i],
        s: 84 - i * 1.3,
        sec: "Fixture sector",
      })),
    },
  },
  {
    name: "pm_reading",
    at_ms: 47000,
    payload: { model: "fixture-provider", candidates: 16 },
  },
  {
    name: "pm_decided",
    at_ms: 85000,
    payload: { raw_buys: 2, raw_sells: 0, buy_tickers: ["ALFA", "BRVO"] },
  },
  {
    name: "done",
    at_ms: 90000,
    payload: { trace_id: "fixture-trace", proposed: 2, approved: 1, vetoed: 1 },
  },
];
export const fixtureTrace: DecisionTraceDoc = {
  trace_id: "fixture-trace",
  portfolio_id: "fixture",
  started_at: "2026-09-06T12:00:00",
  duration_ms: 90000,
  final_summary: { total_proposed: 2 },
  steps: [
    {
      step_name: "ai_allocator_call",
      started_at: "2026-09-06T12:00:47",
      duration_ms: 38000,
      model: "fixture-provider",
      finish_reason: "end_turn",
      response_char_count: 960,
      raw_response: JSON.stringify({
        allocation_plan: [
          {
            ticker: "ALFA",
            shares: 80,
            price: 100,
            reasoning: "Sample catalyst rationale for ALFA.",
          },
          {
            ticker: "BRVO",
            shares: 900,
            price: 100,
            reasoning: "Sample model rationale, not the validator reason.",
          },
        ],
        sells: [],
        portfolio_thesis:
          "Sample thesis: add ALFA on its dated catalyst and keep the current book.",
        decision_notes: [
          {
            subject: "Sample concentration note",
            hypothesis: "ALFA and HOLD-A share one sample driver.",
            watch_condition: "Sample watch condition.",
            invalidation: "Sample invalidation.",
          },
        ],
      }),
    },
    {
      step_name: "ai_allocator_parse",
      parsed_buys: [
        {
          _proposal_id: "fixture-pass",
          ticker: "ALFA",
          shares: 80,
          price: 100,
          reasoning: "Sample catalyst rationale for ALFA.",
        },
        {
          _proposal_id: "fixture-reject",
          ticker: "BRVO",
          shares: 900,
          price: 100,
          reasoning: "Sample model rationale, not the validator reason.",
        },
      ],
      journal_draft:
        "ALFA has the stronger catalyst. BRVO remains a sample alternative.",
    },
    {
      step_name: "ai_allocator_validate",
      validations: [
        {
          proposal_id: "fixture-pass",
          ticker: "ALFA",
          action_type: "BUY",
          shares: 80,
          price: 100,
          accepted: true,
        },
        {
          proposal_id: "fixture-reject",
          ticker: "BRVO",
          action_type: "BUY",
          shares: 900,
          price: 100,
          accepted: false,
          rejection_reason:
            "Position-size limit: sample proposal exceeds the configured cap.",
        },
      ],
    },
  ],
};
export const fixturePacket: PendingSlot = {
  pending: true,
  trace_id: "fixture-trace",
  summary: {
    total_proposed: 2,
    approved: 1,
    modified: 0,
    vetoed: 1,
    can_execute: true,
  },
  approved: [
    {
      original: {
        proposal_id: "fixture-pass",
        ticker: "ALFA",
        action_type: "BUY",
        shares: 80,
        price: 100,
        stop_loss: null,
        take_profit: null,
      },
      decision: "APPROVE",
      ai_reasoning: "Sample rationale.",
      confidence: 80,
    },
  ],
};
export function fixtureProps(step: number): DecisionFieldProps {
  const progress: AnalyzeProgressDoc = {
    status: step < 7 ? "running" : "complete",
    portfolio_id: "fixture",
    mode: "full",
    started_at: "2026-09-06T12:00:00",
    elapsed_ms: fixtureStages[step].at_ms,
    stages: fixtureStages.slice(0, step + 1),
    ...(step >= 5
      ? {
          thinking:
            "ALFA has the stronger catalyst. BRVO has incomplete evidence. HOLD-A remains in the current book. I am comparing ALFA with BRVO before proposing an allocation.",
          output_chars: 1810,
        }
      : {}),
    ...(step === 3
      ? { counters: { scoring: { current: 328, total: 680 } } }
      : {}),
  };
  return {
    pid: "fixture",
    name: "FIXTURE DESK",
    mode: "full",
    book: fixtureBook,
    progress,
    trace: step === 7 ? fixtureTrace : undefined,
    packet: step === 7 ? fixturePacket : undefined,
    running: step < 7,
    waiting: false,
    sealing: false,
    failed: false,
  };
}
