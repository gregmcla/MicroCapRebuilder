/** Talk First in Trade Review: the operator's plan and the PM's answer to it,
 *  in the order both views show them. Shared by Classic (PlanResponse) and
 *  Liquid Metal (PlanResponseWorld); each view applies its own casing to the
 *  few headings, the sentences here are the same in both. */

import type { OperatorPlan, OperatorPlanReview, PlanDeparture, PlanResponse } from "../lib/types";

export type PlanRow =
  | { kind: "notice"; text: string; detail?: string }
  | { kind: "missing"; text: string; detail?: string }
  | { kind: "departure"; text: string }
  | { kind: "flag"; text: string }
  | { kind: "item"; label: string; text: string; status: string; why?: string }
  | { kind: "written"; limits: string[]; goals: string[]; notes: string; stamp: string };

const MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];

/** "Dec 11, 16:05" from a naive ISO stamp, read as written (desk-local time). */
export function planStamp(iso: string | null | undefined): string {
  const m = /^(\d{4})-(\d{2})-(\d{2})T(\d{2}):(\d{2})/.exec(iso ?? "");
  if (!m) return iso ?? "an unknown time";
  return `${MONTHS[Number(m[2]) - 1]} ${Number(m[3])}, ${m[4]}:${m[5]}`;
}

/** Where a plan came from, for the line under it. */
export function planOrigin(plan: OperatorPlan): string {
  const approved = `Approved ${planStamp(plan.approved_at)}`;
  return plan.chat_id
    ? `${approved}, conversation as of ${planStamp(plan.as_of)}.`
    : `${approved}. Written by hand, not in a chat.`;
}

const LIMIT_STATUS: Record<string, string> = { followed: "Followed", not_followed: "Not followed" };
const GOAL_STATUS: Record<string, string> = {
  done: "Done",
  partly_done: "Partly done",
  not_done: "Not done",
  not_done_mode: "Out of reach in this mode",
};

const trimEnd = (s: string) => s.trim().replace(/[.\s]+$/, "");

/** A validation reason, as the end of "…because {words}". */
export function reasonWords(reason: string | null | undefined): string {
  const r = (reason ?? "").trim();
  if (!r) return "of a safety check";
  const paren = /^dropped in validation \((.+)\)$/.exec(r);
  if (paren) return `it failed validation (${paren[1]})`;
  if (r.startsWith("constraint engine: ")) return `the portfolio limits refused it (${r.slice(19)})`;
  if (r.startsWith("mandate evidence rejected: ")) return `its mandate evidence was rejected (${r.slice(27)})`;
  if (r.startsWith("mission: ")) return `the desk's mission held it (${r.slice(9)})`;
  return r;
}

export function departureText(d: PlanDeparture): string {
  if (d.source === "pm") {
    return `The plan said ${trimEnd(d.plan_said)}; I proposed ${trimEnd(d.proposed)} because ${trimEnd(d.because)}.`;
  }
  const action = (d.action_type || "trade").toLowerCase();
  return `Your plan named ${d.ticker}; a safety check removed the ${action} because ${trimEnd(reasonWords(d.because))}.`;
}

const actionWord = (a: string) => (a.toUpperCase() === "SELL" ? "Sell" : a.toUpperCase() === "BUY" ? "Buy" : a);

/** One plain line per proposal that names a ticker a limit is about. */
export function limitedLine(limitText: string): string {
  return `Touches a name your plan limited: “${limitText}”`;
}

export function flagsByProposal(review: OperatorPlanReview | null | undefined): Map<string, string[]> {
  const out = new Map<string, string[]>();
  for (const f of review?.limit_flags ?? []) {
    if (f.kind !== "names_limited_ticker" || !f.proposal_id) continue;
    const lines = out.get(f.proposal_id) ?? [];
    const line = limitedLine(f.limit_text);
    if (!lines.includes(line)) lines.push(line);
    out.set(f.proposal_id, lines);
  }
  return out;
}

function answers(response: PlanResponse | null, key: "limits" | "goals") {
  const by = new Map<number, { status: string; why: string }>();
  for (const e of response?.[key] ?? []) by.set(e.item, e);
  return by;
}

function listWords(items: string[]): string {
  if (items.length <= 2) return items.join(" and ");
  return `${items.slice(0, -1).join(", ")} and ${items[items.length - 1]}`;
}

const PM_SILENT = "The PM did not include a plan response.";

export function planRows(review: OperatorPlanReview): PlanRow[] {
  const rows: PlanRow[] = [];
  if (review.state === "unreadable") {
    rows.push({ kind: "notice", text: review.notice ?? "The desk's plan could not be read, so this run was not steered.", detail: review.error });
    return rows;
  }
  if (review.state === "not_used") {
    rows.push({ kind: "notice", text: review.notice ?? "This run did not use the plan. It is still waiting for the next Analyze." });
  }
  if (review.state === "steered" && review.response_missing) {
    rows.push({
      kind: "missing",
      text: "The PM did not respond to the plan.",
      detail: review.problem && review.problem !== PM_SILENT ? review.problem : undefined,
    });
  }
  for (const d of review.departures ?? []) rows.push({ kind: "departure", text: departureText(d) });
  // One line per limit naming the proposals that touch it. A limit the PM
  // reports not following shows as "Not followed" on its own item below.
  const touched = new Map<number, { text: string; trades: string[] }>();
  for (const f of review.limit_flags ?? []) {
    if (f.kind !== "names_limited_ticker") continue;
    const entry = touched.get(f.limit) ?? { text: f.limit_text, trades: [] };
    const trade = `${actionWord(f.action_type).toLowerCase()} ${f.ticker}`;
    if (!entry.trades.includes(trade)) entry.trades.push(trade);
    touched.set(f.limit, entry);
  }
  for (const { text, trades } of touched.values()) {
    const list = listWords(trades);
    rows.push({
      kind: "flag",
      text: `${list[0].toUpperCase()}${list.slice(1)} ${trades.length > 1 ? "touch" : "touches"} a name your plan limited: “${text}”`,
    });
  }
  const plan = review.plan;
  if (plan && review.state === "steered") {
    const lim = answers(review.response, "limits");
    const goal = answers(review.response, "goals");
    plan.limits.forEach((item, i) => {
      const a = lim.get(i + 1);
      rows.push({ kind: "item", label: `Limit ${i + 1}`, text: item.text, status: a ? LIMIT_STATUS[a.status] ?? a.status : "No answer", why: a?.why || undefined });
    });
    plan.goals.forEach((item, i) => {
      const a = goal.get(i + 1);
      rows.push({ kind: "item", label: `Goal ${i + 1}`, text: item.text, status: a ? GOAL_STATUS[a.status] ?? a.status : "No answer", why: a?.why || undefined });
    });
  }
  if (plan) {
    rows.push({
      kind: "written",
      limits: plan.limits.map((l) => l.text),
      goals: plan.goals.map((g) => g.text),
      notes: plan.notes,
      stamp: planOrigin(plan),
    });
  }
  return rows;
}

/** The heading over the plan block, in sentence case (Liquid Metal title-cases it). */
export function planHeading(review: OperatorPlanReview): string {
  if (review.state === "unreadable") return "Your plan could not be read";
  if (review.state === "not_used") return "Your plan was not used";
  return "Your plan for this run";
}
