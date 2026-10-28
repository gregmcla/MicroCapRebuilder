// Throwaway local preview served from a snapshot of the live API; writes are refused.
// ?review=1 adds a waiting MAX batch built from MAX's real Oct 24 proposals.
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
const realFetch = window.fetch.bind(window);
window.fetch = async (input: RequestInfo | URL, init?: RequestInit) => {
  const url = new URL(typeof input === "string" ? input : input instanceof URL ? input.href : input.url, location.href);
  if (!url.pathname.startsWith("/api/")) return realFetch(input, init);
  if (init?.method && init.method !== "GET") return new Response('{"detail":"preview is read-only"}', { status: 405 });
  const key = url.pathname.slice(4) + url.search;
  const body = snap[key];
  return new Response(JSON.stringify(body ?? { detail: `Not in the preview snapshot: ${key}` }), {
    status: body === undefined ? 404 : 200, headers: { "Content-Type": "application/json" },
  });
};
if (!location.hash) location.hash = "#/";
const client = new QueryClient({ defaultOptions: { queries: { refetchOnWindowFocus: false, retry: false, staleTime: 10_000 } } });
createRoot(document.getElementById("root")!).render(<QueryClientProvider client={client}><ControlRoomApp /></QueryClientProvider>);
