// Throwaway local preview served from a snapshot of the live API; writes are refused.
// ?review=1 adds a waiting MAX batch built from MAX's real Oct 24 proposals.
// ?plan=1 (with ?review=1) adds a canned Talk First plan and PM response to that batch;
// ?plan=missing | notused | unreadable shows the other states.
import { createRoot } from "react-dom/client";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import "@fontsource-variable/geist";
import "@fontsource/monaspace-neon/400.css";
import "@fontsource/monaspace-neon/500.css";
import "@fontsource/monaspace-neon/600.css";
import "../src/index.css";
import ControlRoomApp from "../src/control-room";
import snapshot from "./home-snapshot.local.json";

const snap = snapshot as Record<string, unknown>;
if (new URLSearchParams(location.search).get("review") === "1") {
  const slot = snap["__review_pending_max"] as { trace_id: string; approved: unknown[] };
  snap["/max/analyze/pending"] = slot;
  (snap["/fleet/obligations"] as { items: unknown[] }).items.unshift({
    kind: "pending_batch", portfolio_id: "max", name: "MAX", age_s: 180,
    headline: `${slot.approved.length} trades awaiting review`, detail: `${slot.approved.length} buys`,
    batch: { mode: "full", trace_id: slot.trace_id, buys: slot.approved.length, sells: 0, validator_rejected: 0, total: slot.approved.length },
  });
}
const planParam = new URLSearchParams(location.search).get("plan");
if (planParam && snap["/max/analyze/pending"]) {
  const plan = {
    plan_id: "5c1d0e8a9b2f4c6d8e0f1a2b3c4d5e6f", desk: "max", chat_id: "0f9e8d7c6b5a49382716051f2e3d4c5b",
    model: "claude-opus-5-5", created_at: "2026-10-24T17:52:00", approved_at: "2026-10-24T17:58:00", as_of: "2026-10-24T17:40:00",
    limits: [
      { text: "Keep any single tanker under 20% of the book", tickers: ["FRO", "HAFN", "STNG"] },
      { text: "No new software names this week", tickers: ["SHOP"] },
    ],
    goals: [{ text: "Add one insurance name if the board has a clean one", tickers: [] }],
    notes: "Oil is doing the work; don't chase it.",
    baseline: { STNG: { held_shares: 0, price: 51.3, stop: null, source: "chat" }, FRO: { held_shares: 0, price: 53.12, stop: null, source: "chat" }, HAFN: { held_shares: 0, price: 6.42, stop: null, source: "chat" }, SHOP: { held_shares: 0, price: null, stop: null, source: "unknown" } },
    edited_from_draft: true, reactivated_from: null,
  };
  const response = {
    limits: [
      { item: 1, status: "followed", why: "FRO is 18.7% of the book and HAFN 16.6%." },
      { item: 2, status: "not_followed", why: "SHOP scored first on the board and fits the mandate." },
    ],
    goals: [{ item: 1, status: "done", why: "HCI is the insurance name." }],
    departures: [{ plan_said: "no new software names this week", proposed: "a starter SHOP position", because: "it scored first on the board and the size is small" }],
  };
  const flags = (s: { approved: { original: { proposal_id: string; ticker: string; action_type: string } }[] }) =>
    s.approved.flatMap((r) => plan.limits.flatMap((l, i) => (l.tickers.includes(r.original.ticker) ? [{ kind: "names_limited_ticker", limit: i + 1, limit_text: l.text, proposal_id: r.original.proposal_id, ticker: r.original.ticker, action_type: r.original.action_type }] : [])));
  const slot = snap["/max/analyze/pending"] as { approved: { original: { proposal_id: string; ticker: string; action_type: string } }[]; operator_plan?: unknown; steered?: boolean };
  const systemDep = { source: "system", ticker: "STNG", action_type: "BUY", proposal_id: null, because: "constraint engine: sector cap Energy 35%" };
  const empty = { response: null, response_missing: false, problem: null, departures: [], limit_flags: [], unanswered: { limits: [], goals: [] } };
  slot.steered = planParam !== "notused" && planParam !== "unreadable";
  slot.operator_plan =
    planParam === "missing" ? { state: "steered", plan, response: null, response_missing: true, problem: "The plan response did not match its format ('why' is a required property at goals/0).", departures: [systemDep], limit_flags: flags(slot), unanswered: { limits: [1, 2], goals: [1] } }
    : planParam === "notused" ? { ...empty, state: "not_used", plan, notice: "The PM call did not complete, so the plan was not used. It is still waiting for the next Analyze." }
    : planParam === "unreadable" ? { ...empty, state: "unreadable", plan: null, notice: "The desk's plan could not be read, so this run was not steered. Approving a new plan replaces it.", error: "active_plan.json is not valid JSON (Expecting value: line 1 column 1 (char 0))" }
    : { state: "steered", plan, response, response_missing: false, problem: null,
        departures: [{ source: "pm", ...response.departures[0] }, systemDep],
        limit_flags: [...flags(slot), { kind: "pm_reported_not_followed", limit: 2, limit_text: plan.limits[1].text, why: response.limits[1].why }],
        unanswered: { limits: [], goals: [] } };
}
const realFetch = window.fetch.bind(window);
window.fetch = async (input: RequestInfo | URL, init?: RequestInit) => {
  const url = new URL(typeof input === "string" ? input : input instanceof URL ? input.href : input.url, location.href);
  if (!url.pathname.startsWith("/api/")) return realFetch(input, init);
  const params = new URLSearchParams(location.search);
  if (init?.method && init.method !== "GET" && params.get("review") === "1") {
    const json = (body: unknown, status = 200) => new Response(JSON.stringify(body), { status, headers: { "Content-Type": "application/json" } });
    const slot = snap["__review_pending_max"] as { trace_id: string; approved: { original: { proposal_id: string; ticker: string; action_type: string; shares: number; price: number } }[] };
    const sent = JSON.parse(String(init.body ?? "{}"));
    if (url.pathname.endsWith("/analyze/discard")) {
      snap["/max/analyze/pending"] = { pending: false };
      return json({ discarded: true, trace_id: sent.expected_trace_id });
    }
    if (url.pathname.endsWith("/analyze/decisions")) {
      const decisions = Object.fromEntries(Object.entries(sent.decisions ?? {}).filter(([, v]) => v));
      snap["/max/analyze/decisions"] = { trace_id: slot.trace_id, decisions };
      return json(snap["/max/analyze/decisions"]);
    }
    const picked = slot.approved.filter((r) => (sent.accepted_proposal_ids ?? sent.selected_proposal_ids ?? []).includes(r.original.proposal_id));
    if (url.pathname.endsWith("/execute/preview")) {
      const cashNow = (snap["/max/state"] as { cash: number }).cash;
      const cost = picked.filter((r) => r.original.action_type === "BUY").reduce((a, r) => a + r.original.shares * r.original.price, 0);
      const shortfall = Math.max(0, cost - cashNow);
      return json({ feasible: shortfall === 0, cash_now: cashNow, proceeds: 0, cost, cash_after: cashNow - cost, shortfall, dependent_buys: [], constraint_source: "preview", prices: "decision_time", trace_id: slot.trace_id, mode: "full",
        decisions: picked.map((r) => ({ proposal_id: r.original.proposal_id, ticker: r.original.ticker, action_type: r.original.action_type, requested_shares: r.original.shares, authorized_shares: shortfall ? 0 : r.original.shares, outcome: shortfall ? "REJECT" : "ACCEPT", reason_codes: shortfall ? ["INSUFFICIENT_CASH"] : [] })) });
    }
    if (url.pathname.endsWith("/execute")) {
      const fills = picked.map((r, i) => ({ transaction_id: `preview-${i}`, ticker: r.original.ticker, action: r.original.action_type, shares: r.original.shares, price: r.original.price, total_value: r.original.shares * r.original.price }));
      const half = Math.ceil(fills.length / 2);
      const drop = (x: { ticker: string; action: string; shares: number }, retryable = false) => ({ ticker: x.ticker, action_type: x.action, shares: x.shares, reason: "quotes diverged 5.2%", dropped_at: "price_validation", retryable });
      const summary = (dropped: unknown[]) => ({ proposed: { buys: fills.length, sells: 0 }, executed: { buys: 0, sells: 0 }, dropped });
      switch (params.get("outcome")) {
        case "partial": return json({ executed: half, transactions: fills.slice(0, half), execution_summary: summary(fills.slice(half).map((x) => drop(x))) });
        case "dropped": return json({ executed: 0, transactions: [], terminal: true, execution_summary: summary(fills.map((x) => drop(x))) });
        case "retry": return json({ executed: 0, transactions: [], retryable: true, retryable_proposal_ids: picked.map((r) => r.original.proposal_id), execution_summary: summary(fills.map((x) => drop(x, true))) });
        case "blocked": return json({ executed: 0, blocked: true, blocked_reason: "market_closed", message: "Execution window is closed. Your decisions are saved." });
        case "conflict": return json({ detail: "slot already claimed" }, 409);
        case "failed": return json({ detail: "price feed unavailable" }, 500);
        default: return json({ executed: fills.length, transactions: fills, execution_summary: summary([]) });
      }
    }
  }
  if (init?.method && init.method !== "GET") return new Response('{"detail":"preview is read-only"}', { status: 405 });
  const key = url.pathname.slice(4) + url.search;
  const liveMatch = new URLSearchParams(location.search).get("live") === "1" && url.pathname.match(/^\/api\/([^/]+)\/analyze\/progress$/);
  if (liveMatch) {
    const doc = snap[`/${liveMatch[1]}/analyze/progress`] as { stages: { at_ms: number }[]; thinking?: string } | undefined;
    const start = ((window as unknown as { __runStart?: number }).__runStart ??= Date.now());
    const passed = (Date.now() - start) / 1000;
    const shown = Math.floor(passed / 4);
    const stages = (doc?.stages ?? []).slice(0, shown + 1);
    const over = shown >= (doc?.stages ?? []).length;
    return new Response(JSON.stringify({ ...doc, status: over ? "complete" : "running", started_at: new Date(start + 1000).toISOString(), stages, thinking: (doc?.thinking ?? "").slice(0, Math.floor(passed * 60)) }), { status: 200, headers: { "Content-Type": "application/json" } });
  }
  let body = snap[key];
  // ?moves=1: pretend five-close moves on a recorded run, because runs before the field have none.
  if (new URLSearchParams(location.search).get("moves") === "1" && /\/analyze\/progress$/.test(url.pathname) && body) {
    const doc = body as { stages?: { payload?: { cast?: { t: string; m5?: number | null }[] } }[] };
    body = { ...doc, stages: doc.stages?.map((st) => (st.payload?.cast ? { ...st, payload: { ...st.payload, cast: st.payload.cast.map((c, i) => ({ ...c, m5: i % 7 === 6 ? null : Math.round(((i * 37) % 23 - 9) * 10.3) / 10 })) } } : st)) };
  }
  return new Response(JSON.stringify(body ?? { detail: `Not in the preview snapshot: ${key}` }), {
    status: body === undefined ? 404 : 200, headers: { "Content-Type": "application/json" },
  });
};
if (!location.hash) location.hash = "#/";
const client = new QueryClient({ defaultOptions: { queries: { refetchOnWindowFocus: false, retry: false, staleTime: 10_000 } } });
createRoot(document.getElementById("root")!).render(<QueryClientProvider client={client}><ControlRoomApp /></QueryClientProvider>);
