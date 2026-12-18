import type { OperatorPlan, OperatorPlanReview } from "../../lib/types";

export const plan: OperatorPlan = {
  plan_id: "a".repeat(32),
  desk: "max",
  chat_id: "b".repeat(32),
  model: "claude-opus-5-5",
  created_at: "2026-12-11T16:00:00",
  approved_at: "2026-12-11T16:05:00",
  as_of: "2026-12-11T15:58:00",
  limits: [{ text: "Leave IBEX alone", tickers: ["IBEX"] }, { text: "No new energy names", tickers: [] }],
  goals: [{ text: "Trim FRO below 10%", tickers: ["FRO"] }],
  notes: "Be patient this week",
  baseline: { IBEX: { held_shares: 300, price: 12.5, stop: 11, source: "chat" } },
  edited_from_draft: false,
  reactivated_from: null,
};

export const steered: OperatorPlanReview = {
  state: "steered",
  plan,
  response: {
    limits: [{ item: 1, status: "not_followed", why: "The stop broke overnight." }],
    goals: [{ item: 1, status: "done", why: "Sold 2,000 FRO." }],
    departures: [{ plan_said: "leave IBEX alone", proposed: "selling IBEX", because: "its stop broke at $10.90." }],
  },
  response_missing: false,
  problem: null,
  departures: [
    { source: "pm", plan_said: "leave IBEX alone", proposed: "selling IBEX", because: "its stop broke at $10.90." },
    { source: "system", ticker: "FRO", action_type: "SELL", proposal_id: "p-fro2", because: "dropped in validation (not-held / phantom stop-breach / share-cap)" },
  ],
  limit_flags: [
    { kind: "names_limited_ticker", limit: 1, limit_text: "Leave IBEX alone", proposal_id: "p-ibex", ticker: "IBEX", action_type: "SELL" },
    { kind: "pm_reported_not_followed", limit: 1, limit_text: "Leave IBEX alone", why: "The stop broke overnight." },
  ],
  unanswered: { limits: [2], goals: [] },
};

export const missing: OperatorPlanReview = {
  ...steered,
  response: null,
  response_missing: true,
  problem: "The plan response did not match its format ('why' is a required property at limits/0).",
  departures: [steered.departures[1]],
  limit_flags: [steered.limit_flags[0]],
  unanswered: { limits: [1, 2], goals: [1] },
};

export const notUsed: OperatorPlanReview = {
  state: "not_used",
  plan,
  notice: "The PM call did not complete, so the plan was not used. It is still waiting for the next Analyze.",
  response: null,
  response_missing: false,
  problem: null,
  departures: [],
  limit_flags: [],
  unanswered: { limits: [], goals: [] },
};

export const unreadable: OperatorPlanReview = {
  state: "unreadable",
  plan: null,
  notice: "The desk's plan could not be read, so this run was not steered. Approving a new plan replaces it.",
  error: "active_plan.json is not valid JSON",
  response: null,
  response_missing: false,
  problem: null,
  departures: [],
  limit_flags: [],
  unanswered: { limits: [], goals: [] },
};
