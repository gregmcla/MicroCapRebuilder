// Preview fixture for the Mandate gate: ?mandate=full|off|offrows|running|interrupted|failed|preserved|names|empty|shadow.
// Built from the snapshot's first 60 watchlist names, with verdicts in every class, one override,
// one pin, a held name judged out and a creation name judged out. Everything is in memory: overrides
// and pins work, Judge again and Run a full pass answer the way a server with no key does, and
// saving the Settings switch starts a pass that ends the same way. No model is ever called.
type Json = Record<string, unknown>;
interface Row {
  ticker: string; name: string; verdict: "in" | "borderline" | "out" | null; reason: string; basis: string | null;
  judged_at: string | null; score: number | null; rank: number | null; on_board: boolean; pinned: boolean; held: boolean;
  override: { action: "in" | "out"; note: string; at: string | null } | null; override_predates_dna: boolean;
  named_at_creation: boolean; status: "waiting" | "out" | "on_board" | "eligible_below_cutoff";
}

const NO_KEY = "No Anthropic key is set on this server.";
const REASONS_OUT = [
  "A regional bank; its business has nothing to do with AI.",
  "Sells groceries; no AI product or spending in its filings.",
  "A shipping company; AI is not part of what it sells.",
  "Makes dental products; no AI link.",
];
const REASONS_BORDER = ["Uses AI inside its own software but sells mostly ordinary services.", "AI is one product line among many."];

export function mandateFixture(snap: Record<string, unknown>, mode: string) {
  const cands = ((snap["/max/watchlist"] as { candidates: { ticker: string; score: number; blended?: number; sector?: string }[] }).candidates ?? []).slice(0, 60);
  const positions = ((snap["/max/state"] as { positions?: { ticker: string }[] }).positions ?? []).map((p) => p.ticker);
  const state = { pass: { status: "none" } as Json, last_scan: null as Json | null, mode: mode === "off" || mode === "offrows" ? "off" : mode === "shadow" ? "shadow" : "enforce", started: 0 };
  const overrides: Record<string, { action: "in" | "out"; note: string; at: string | null }> = {};
  const pins = new Set<string>();
  const names: Record<string, string> = {};
  cands.forEach((c, i) => (names[c.ticker] = `${c.ticker} ${["Holdings", "Systems", "Group", "Labs", "Corp"][i % 5]}`));
  const ticks = cands.map((c) => c.ticker);
  const verdictOf = (i: number): Row["verdict"] => (mode === "empty" ? null : i % 7 === 3 ? "borderline" : i % 3 === 1 ? "out" : "in");
  const heldOut = ticks.find((t, i) => verdictOf(i) === "out" && positions.length > 0 && i === 4) ?? ticks[4];
  const created = new Set([ticks[1], ticks[7]]);
  pins.add(ticks[2]);
  overrides[ticks[10]] = { action: "in", note: "", at: "2026-12-01T09:00:00" };
  overrides[ticks[13]] = { action: "out", note: "", at: "2026-12-18T09:30:00" };

  if (mode === "running") state.pass = { status: "running", started_at: "2026-12-18T09:00:00", done: 40, total: 300 };
  if (mode === "interrupted") state.pass = { status: "interrupted", started_at: "2026-12-18T09:00:00", done: 120, total: 300 };
  if (mode === "failed") state.pass = { status: "error", error: NO_KEY, finished_at: "2026-12-18T09:05:00" };
  if (mode === "full" || mode === "shadow" || mode === "names" || mode === "preserved") {
    state.pass = { status: "complete", started_at: "2026-12-17T08:00:00", finished_at: "2026-12-17T08:09:00", done: 300, total: 300, cost_usd: 0.62, judged: 300, failed: 0, skipped: 0, waiting: 0 };
  }
  if (mode === "preserved") {
    state.last_scan = { mode: "enforce", status: "blocked", failed: 0, reason: "mandate gate: only 3 names eligible (need 20); board kept", pool: 60 };
  }
  if (mode === "names") state.last_scan = { mode: "enforce", status: "pass", failed: 4, reason: null, pool: 60 };

  const doc = () => {
    const eligible = (t: string, v: Row["verdict"]) => (overrides[t] ? overrides[t].action === "in" : v === "in" || v === "borderline") || pins.has(t);
    const rows: Row[] = ticks.map((t, i) => {
      const c = cands[i];
      const v: Row["verdict"] = t === heldOut ? "out" : created.has(t) ? "out" : verdictOf(i);
      const ov = overrides[t] ?? null;
      const effective = ov ? ov.action : v;
      const ok = effective === null && !pins.has(t) ? null : eligible(t, v);
      const onBoard = ok === true && i < 40;
      const status: Row["status"] = ok === null ? "waiting" : ok === false ? "out" : onBoard ? "on_board" : "eligible_below_cutoff";
      return {
        ticker: t, name: names[t], verdict: v,
        reason: v === "out" ? (created.has(t) ? "Retail chain; the DNA names AI companies only." : REASONS_OUT[i % REASONS_OUT.length]) : v === "borderline" ? REASONS_BORDER[i % 2] : v === "in" ? "Builds AI products." : "",
        basis: v ? "description" : null, judged_at: v ? "2026-12-17T08:05:00" : null,
        score: c.blended ?? c.score, rank: i + 1, on_board: onBoard, pinned: pins.has(t), held: t === heldOut, override: ov,
        override_predates_dna: !!ov && (ov.at ?? "") < "2026-12-18T09:00:00", named_at_creation: created.has(t), status,
      };
    });
    const counts = { in: 0, borderline: 0, out: 0, waiting: 0 };
    rows.forEach((r) => {
      const e = r.override ? r.override.action : r.verdict;
      counts[(e ?? "waiting") as keyof typeof counts] += 1;
    });
    return {
      mode: state.mode, dna_hash: "fixture", dna_saved_at: "2026-12-18T09:00:00", counts, last_scan: state.last_scan, pass: state.pass,
      estimate: { names: mode === "empty" ? 60 : 300, waiting_for_facts: 0, requests: mode === "empty" ? 2 : 8, est_usd: mode === "empty" ? 0.12 : 0.62, max_names: 3000, usd_left_today: 5 },
      rows: mode === "off" ? [] : rows,
    };
  };
  const json = (body: unknown, status = 200) => new Response(JSON.stringify(body), { status, headers: { "Content-Type": "application/json" } });
  const startPass = () => {
    state.pass = { status: "running", started_at: "2026-12-18T10:00:00", done: 0, total: 300 };
    state.started = Date.now();
    setTimeout(() => {
      state.pass = { status: "error", error: NO_KEY, finished_at: "2026-12-18T10:00:03" };
    }, 3000);
  };
  return {
    async handle(url: URL, init?: RequestInit): Promise<Response | null> {
      const method = init?.method ?? "GET";
      const m = url.pathname.match(/^\/api\/portfolios\/([^/]+)\/(mandate|core)(?:\/(pass|overrides|judge))?(?:\/([^/]+))?$/) ?? url.pathname.match(/^\/api\/portfolios\/([^/]+)\/(core)\/([^/]+)$/);
      if (url.pathname.match(/^\/api\/portfolios\/[^/]+\/config$/) && method === "PUT") {
        const sent = JSON.parse(String(init?.body ?? "{}")) as { changes: { mandate_gate?: { mode?: string } } };
        const next = sent.changes.mandate_gate?.mode;
        const cfg = snap["/portfolios/max/config"] as Json;
        if (next) {
          cfg.mandate_gate = { ...(cfg.mandate_gate as Json | undefined), mode: next };
          const turnedOn = state.mode === "off" && next === "enforce";
          state.mode = next;
          if (turnedOn) startPass();
          return json({ success: true, message: `Config updated. Rescanning watchlist in background.${turnedOn ? " A full pass of the mandate gate is judging companies in the background." : ""}`, rescan_queued: true, mandate_pass: turnedOn ? "started" : null });
        }
        return null;
      }
      if (!m) return null;
      const [, , kind, sub, tail] = m;
      if (kind === "core") {
        const t = (sub ?? "").toUpperCase();
        if (method === "PUT") {
          if (overrides[t]?.action === "out") return json({ detail: "Clear your out override first: a pin and an out override contradict each other." }, 409);
          pins.add(t);
          return json({ ticker: t, pinned: true });
        }
        pins.delete(t);
        return json({ ticker: t, pinned: false, still_core_via_watchlist: false });
      }
      if (!sub && method === "GET") return json(doc());
      if (sub === "pass" && method === "GET") return json(state.pass);
      if (sub === "pass" && method === "POST") {
        if (state.mode === "off") return json({ detail: "Turn the mandate gate on first." }, 400);
        if (state.pass.status === "running") return json({ detail: "A full pass is already running." }, 409);
        startPass();
        return json({ status: "running" });
      }
      if (sub === "overrides" && method === "PUT") {
        const t = (tail ?? "").toUpperCase();
        const sent = JSON.parse(String(init?.body ?? "{}")) as { action: "in" | "out" | "clear"; note?: string };
        if (sent.action === "out" && pins.has(t)) return json({ detail: "Remove the pin first: a pin and an out override contradict each other." }, 409);
        if (sent.action === "clear") delete overrides[t];
        else overrides[t] = { action: sent.action, note: sent.note ?? "", at: new Date().toISOString().slice(0, 19) };
        return json({ ticker: t, override: overrides[t] ?? null });
      }
      if (sub === "judge" && method === "POST") return json({ detail: NO_KEY }, 503);
      return null;
    },
  };
}
