import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";
import type { MandateDoc, MandateRow } from "../../../lib/types";
import type { MandateController } from "../mandateController";
import { MandatePanelView } from "../MandatePanel";

const row = (over: Partial<MandateRow>): MandateRow => ({
  ticker: "AAA", name: "Aaa Inc", verdict: "in", reason: "AI chips", basis: "description",
  judged_at: "2026-12-18T10:00:00", score: 80, rank: 3, on_board: false, pinned: false, held: false,
  override: null, override_predates_dna: false, named_at_creation: false, status: "eligible_below_cutoff", ...over,
});

const doc = (over: Partial<MandateDoc> = {}): MandateDoc => ({
  mode: "enforce", dna_hash: "h", dna_saved_at: "2026-12-18T09:00:00",
  counts: { in: 12, borderline: 1, out: 2, waiting: 5 }, last_scan: null, pass: { status: "none" },
  estimate: { names: 300, requests: 8, est_usd: 0.62, max_names: 3000, usd_left_today: 5, waiting_for_facts: 0 },
  rows: [], ...over,
});

const full = (): MandateDoc =>
  doc({
    rows: [
      row({ ticker: "OUTA", name: "Out A", status: "out", verdict: "out", reason: "A bank, not AI.", score: 61.2, rank: 40, held: true }),
      row({ ticker: "OUTB", status: "out", verdict: "out", reason: "Retail.", named_at_creation: true }),
      row({ ticker: "BORD", verdict: "borderline", reason: "Some AI." }),
      row({ ticker: "OVR", override: { action: "in", note: "", at: null }, override_predates_dna: true }),
      row({ ticker: "PINNED", pinned: true, on_board: true, status: "on_board" }),
    ],
  });

const ctl = (over: Partial<MandateController> = {}): MandateController => ({
  doc: doc(), loading: false, loadError: null, retry: () => {}, query: "", setQuery: () => {}, answer: "",
  confirming: false, ask: () => {}, cancel: () => {}, start: () => {}, passBusy: false, act: () => {},
  busyKey: null, error: null, note: null, expanded: new Set(), expand: () => {}, ...over,
});

const render = (over: Partial<MandateController> = {}) => renderToStaticMarkup(<MandatePanelView c={ctl(over)} />);

const NO_DECORATION = /status-dot|\bled\b|accent|border-left|pill|tracked/;

describe("Classic Mandate panel", () => {
  it("off with no rows shows only the gate-off line", () => {
    const html = render({ doc: doc({ mode: "off", rows: [] }) });
    expect(html).toContain("The mandate gate is off for this desk. Turn it on in Settings to keep companies outside the DNA off this watchlist.");
    expect(html).not.toContain("Run a full pass");
    expect(html).not.toContain("Excluded");
    expect(html).not.toContain("Judged against");
  });

  it("shows the summary, search, pass button and three lists when full", () => {
    const html = render({ doc: full() });
    expect(html).toContain("Judged against this desk&#x27;s DNA (saved Dec 18): 12 in, 1 borderline, 2 out, 5 waiting.");
    expect(html).toContain("Ask about a company");
    expect(html).toContain("Run a full pass");
    expect(html).toContain("<h3>Excluded</h3>");
    expect(html).toContain("<h3>Borderline</h3>");
    expect(html).toContain("<h3>Your overrides</h3>");
    expect(html).toContain("A bank, not AI.");
    expect(html).toContain("held, judged out");
    expect(html).toContain("Count as in");
    expect(html).toContain("Always on board");
    expect(html).toContain("Judge again");
    expect(html).toContain("Count as out");
    expect(html).toContain("Clear my override");
    expect(html).toContain("Remove pin");
    expect(html).toContain("set under an earlier DNA");
    expect(html).not.toMatch(NO_DECORATION);
  });

  it("lists the names the interview named before the rest", () => {
    const html = render({ doc: full() });
    expect(html.indexOf("OUTB")).toBeLessThan(html.indexOf("OUTA"));
  });

  it("running: says how far along and disables the pass button", () => {
    const html = render({ doc: doc({ pass: { status: "running", done: 40, total: 300 } }), passBusy: true });
    expect(html).toContain("Judging 40 of 300 companies against the DNA…");
    expect(html).toMatch(/<button[^>]*disabled=""[^>]*>Judging…<\/button>/);
  });

  it("interrupted and failed passes say so in words", () => {
    expect(render({ doc: doc({ pass: { status: "interrupted" } }) })).toContain(
      "The last full pass stopped before it finished. Run it again to judge the rest.",
    );
    expect(render({ doc: doc({ pass: { status: "error", error: "No Anthropic key is set on this server." } }) })).toContain(
      "The last full pass failed: No Anthropic key is set on this server.",
    );
  });

  it("preserved board and failed names", () => {
    const last_scan = { status: "blocked", failed: 3, reason: "mandate gate: only 3 names eligible (need 20); board kept as is" } as MandateDoc["last_scan"];
    const html = render({ doc: doc({ last_scan }) });
    expect(html).toContain("Board kept at the last scan: only 3 names eligible (need 20); board kept as is.");
    expect(html).toContain("3 couldn&#x27;t be judged at the last scan and will be tried again.");
  });

  it("empty lists say so", () => {
    const html = render({ doc: doc({ rows: [row({ status: "on_board", on_board: true })] }) });
    expect(html).toContain("No company has been judged out yet.");
    expect(html).toContain("No borderline companies.");
    expect(html).toContain("You have no overrides or pins.");
  });

  it("the confirm shows the estimate with Start and Cancel; the button waits meanwhile", () => {
    const html = render({ doc: full(), confirming: true });
    expect(html).toContain("Judge 300 companies in 8 requests, about $0.62. Start?");
    expect(html).toContain(">Start<");
    expect(html).toContain(">Cancel<");
    expect(html).toMatch(/<button[^>]*disabled=""[^>]*>Run a full pass<\/button>/);
  });

  it("a search answer and an action failure are shown inline", () => {
    const html = render({ doc: full(), answer: "OUTA was judged out: A bank, not AI.", error: "No Anthropic key is set on this server." });
    expect(html).toContain("OUTA was judged out: A bank, not AI.");
    expect(html).toContain('role="alert"');
    expect(html).toContain("No Anthropic key is set on this server.");
  });

  it("a busy action disables the other buttons and says Working", () => {
    const html = render({ doc: full(), busyKey: "judge:OUTA" });
    expect(html).toContain("Working…");
    expect(html).toMatch(/<button[^>]*disabled=""[^>]*>Count as in<\/button>/);
  });

  it("long lists show the first rows and a Show all button", () => {
    const rows = Array.from({ length: 130 }, (_, i) => row({ ticker: `T${String(i).padStart(3, "0")}`, status: "out", verdict: "out", score: 200 - i }));
    const html = render({ doc: doc({ rows }) });
    expect(html).toContain("T099");
    expect(html).not.toContain("T100<");
    expect(html).toContain("Show all 130");
    expect(render({ doc: doc({ rows }), expanded: new Set(["excluded"]) })).toContain("T129");
  });

  it("says when the source fails or is loading", () => {
    expect(render({ doc: undefined, loadError: new Error("boom") })).toContain("Mandate unavailable");
    expect(render({ doc: undefined, loading: true })).toContain("Reading the mandate…");
  });
});
