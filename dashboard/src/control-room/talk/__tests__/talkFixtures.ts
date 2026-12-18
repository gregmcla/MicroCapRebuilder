import type { TalkRecord } from "../../lib/types";
import type { TalkState } from "../useTalk";

export const ctx: TalkRecord = { type: "context", as_of: "2026-12-18T09:30:00", sections: ["strategy_dna", "books"], model: "claude-opus-5-5", at: "2026-12-18T09:30:00" };

export const answered: TalkRecord[] = [
  ctx,
  { type: "user", kind: "message", text: "Should we trim FRO before the run?", at: "2026-12-18T09:31:00" },
  {
    type: "assistant", kind: "message", model: "claude-opus-5-5", fell_back: false, stop_reason: "end_turn",
    text: "Not yet. **FRO** is 14% of the book.\n\n- The stop is $18.20\n- It closed at $21.40",
    thinking_summary: "Checking FRO's weight against the 20% cap.", cost_usd: 0.21,
  },
];

export const refused: TalkRecord = {
  type: "assistant", kind: "message", model: "claude-opus-5-5", fell_back: false, stop_reason: "refusal",
  stop_details: { type: "refusal", category: "cyber", explanation: null }, text: "", cost_usd: 0.01,
};

export const fellBack: TalkRecord = {
  type: "assistant", kind: "message", model: "claude-opus-4-8", fell_back: true, stop_reason: "end_turn",
  text: "Hold HAFN; it is above its stop.", thinking_summary: "", cost_usd: 0.3,
};

export const drafted: TalkRecord[] = [
  ...answered,
  { type: "user", kind: "make_plan", text: "Make the plan for the next Analyze from this conversation." },
  { type: "assistant", kind: "make_plan", model: "claude-opus-5-5", fell_back: false, stop_reason: "end_turn", text: "{}", cost_usd: 0.2 },
  {
    type: "plan_draft", draft_id: "d".repeat(32), model: "claude-opus-5-5", at: "2026-12-18T09:40:00",
    draft: {
      limits: [{ text: "Keep any single tanker under 20% of the book", tickers: ["FRO", "HAFN"] }],
      goals: [{ text: "Add one name outside shipping", tickers: [] }],
      notes: "Rates are soft into January.",
    },
  },
];

export function talkState(over: Partial<TalkState> = {}): TalkState {
  return {
    phase: "ready", startError: null, asOf: "Desk data as of Dec 18, 09:30.", usage: "$0.21 of the $3.00 limit used",
    items: [], pendingText: null, makingPlan: false, running: false, thinking: "", error: null, ceiling: null,
    draft: null, approved: null, approving: false, approveError: null, text: "", ...over,
  };
}

