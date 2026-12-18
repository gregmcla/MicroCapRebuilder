import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";
import type { MandateDoc, MandateRow } from "../../lib/types";
import type { MandateController } from "../../portfolio/watchlist/mandateController";
import { MandateSectionView } from "../sections/MandateSection";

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

const render = (over: Partial<MandateController> = {}) => renderToStaticMarkup(<MandateSectionView c={ctl(over)} />);

describe("Liquid Metal Mandate section", () => {
  it("off with no rows shows only the gate-off line", () => {
    const html = render({ doc: doc({ mode: "off", rows: [] }) });
    expect(html).toContain("<h2>Mandate</h2>");
    expect(html).toContain("The mandate gate is off for this desk. Turn it on in Settings to keep companies outside the DNA off this watchlist.");
    expect(html).not.toContain("Run A Full Pass");
    expect(html).not.toContain("Excluded");
  });

  it("full: summary, title-case sub-heads, title-case buttons, the same sentences", () => {
    const html = render({ doc: full() });
    expect(html).toContain('<section class="lm-sec lm-mand">');
    expect(html).toContain("Judged against this desk&#x27;s DNA (saved Dec 18): 12 in, 1 borderline, 2 out, 5 waiting.");
    expect(html).toContain("<h3>Excluded</h3>");
    expect(html).toContain("<h3>Borderline</h3>");
    expect(html).toContain("<h3>Your Overrides</h3>");
    expect(html).toContain("Run A Full Pass");
    for (const label of ["Count As In", "Always On Board", "Judge Again", "Count As Out", "Clear My Override", "Remove Pin"]) {
      expect(html).toContain(`>${label}<`);
    }
    expect(html).toContain("A bank, not AI.");
    expect(html).toContain("held, judged out");
    expect(html).toContain("set under an earlier DNA");
    expect(html).toContain("sortb");
    expect(html).not.toMatch(/status-dot|\bled\b|accent|border-left|pill/);
  });

  it("names the interview's own names first", () => {
    const html = render({ doc: full() });
    expect(html.indexOf("OUTB")).toBeLessThan(html.indexOf("OUTA"));
  });

  it("running, interrupted, failed", () => {
    expect(render({ doc: doc({ pass: { status: "running", done: 40, total: 300 } }), passBusy: true })).toContain(
      "Judging 40 of 300 companies against the DNA…",
    );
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

  it("confirm, answer and failure are shown in words", () => {
    const html = render({ doc: full(), confirming: true, answer: "OUTA was judged out: A bank, not AI.", error: "No Anthropic key is set on this server." });
    expect(html).toContain("Judge 300 companies in 8 requests, about $0.62. Start?");
    expect(html).toContain(">Start<");
    expect(html).toContain(">Cancel<");
    expect(html).toContain("OUTA was judged out: A bank, not AI.");
    expect(html).toContain('role="alert"');
    expect(html).toContain("No Anthropic key is set on this server.");
  });

  it("long lists are cut with a Show All button", () => {
    const rows = Array.from({ length: 130 }, (_, i) => row({ ticker: `T${String(i).padStart(3, "0")}`, status: "out", verdict: "out", score: 200 - i }));
    const html = render({ doc: doc({ rows }) });
    expect(html).toContain("Show All 130");
    expect(html).not.toContain("T100<");
  });

  it("source failure and loading", () => {
    expect(render({ doc: undefined, loadError: new Error("boom") })).toContain("Mandate Unavailable");
    expect(render({ doc: undefined, loading: true })).toContain("Reading the mandate…");
  });
});
