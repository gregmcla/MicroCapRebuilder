import { describe, expect, it } from "vitest";
import type { MandateDoc, MandateRow } from "../../../lib/types";
import {
  GATE_OFF_LINE,
  borderlineRows,
  excludedRows,
  heldFlag,
  isBareOff,
  overrideRows,
  passConfirmText,
  reasonText,
  searchAnswer,
  shortDate,
  stateLines,
  summaryLine,
} from "../mandateModel";

const row = (over: Partial<MandateRow>): MandateRow => ({
  ticker: "AAA", name: "Aaa Inc", verdict: "in", reason: "AI chips", basis: "description",
  judged_at: "2026-12-18T10:00:00", score: 80, rank: 3, on_board: false, pinned: false, held: false,
  override: null, override_predates_dna: false, named_at_creation: false, status: "eligible_below_cutoff",
  ...over,
});

const doc = (over: Partial<MandateDoc> = {}): MandateDoc => ({
  mode: "enforce", dna_hash: "h", dna_saved_at: "2026-12-18T09:00:00",
  counts: { in: 12, borderline: 3, out: 40, waiting: 5 },
  last_scan: null, pass: { status: "none" }, estimate: null, rows: [], ...over,
});

describe("summary line", () => {
  it("reads the saved date and the four counts", () => {
    expect(summaryLine(doc())).toBe(
      "Judged against this desk's DNA (saved Dec 18): 12 in, 3 borderline, 40 out, 5 waiting.",
    );
  });
  it("adds the last full pass once one has completed", () => {
    const d = doc({ pass: { status: "complete", finished_at: "2026-12-17T08:00:00", cost_usd: 1.234 } });
    expect(summaryLine(d)).toBe(
      "Judged against this desk's DNA (saved Dec 18): 12 in, 3 borderline, 40 out, 5 waiting. Last full pass Dec 17, $1.23.",
    );
  });
  it("leaves out the saved date when there is none", () => {
    expect(summaryLine(doc({ dna_saved_at: null }))).toMatch(/^Judged against this desk's DNA: 12 in/);
  });
  it("does not move the day with the time zone", () => {
    expect(shortDate("2026-01-01T00:00:00")).toBe("Jan 1");
    expect(shortDate("2026-12-31T23:59:59")).toBe("Dec 31");
    expect(shortDate("nope")).toBeNull();
    expect(shortDate(null)).toBeNull();
  });
});

describe("state lines", () => {
  it("says the gate is off", () => {
    expect(stateLines(doc({ mode: "off" }))).toEqual([GATE_OFF_LINE]);
    expect(GATE_OFF_LINE).toBe(
      "The mandate gate is off for this desk. Turn it on in Settings to keep companies outside the DNA off this watchlist.",
    );
  });
  it("says a pass is running, interrupted or failed", () => {
    expect(stateLines(doc({ pass: { status: "running", done: 40, total: 300 } }))).toEqual([
      "Judging 40 of 300 companies against the DNA…",
    ]);
    expect(stateLines(doc({ pass: { status: "interrupted" } }))).toEqual([
      "The last full pass stopped before it finished. Run it again to judge the rest.",
    ]);
    expect(stateLines(doc({ pass: { status: "error", error: "No Anthropic key is set on this server." } }))).toEqual([
      "The last full pass failed: No Anthropic key is set on this server.",
    ]);
  });
  it("says the board was kept, without the gate prefix", () => {
    const last_scan = {
      status: "blocked", failed: 0,
      reason: "mandate gate: only 3 names eligible (need 20); board kept",
    } as MandateDoc["last_scan"];
    expect(stateLines(doc({ last_scan }))).toEqual([
      "Board kept at the last scan: only 3 names eligible (need 20).",
    ]);
  });
  it("does not say a board was kept when there was none to keep", () => {
    const last_scan = {
      status: "blocked", failed: 0,
      reason: "mandate gate: only 3 names eligible (need 20); no board built yet",
    } as MandateDoc["last_scan"];
    expect(stateLines(doc({ last_scan }))).toEqual(["No board has been built yet: only 3 names eligible (need 20)."]);
  });
  it("says how many names couldn't be judged", () => {
    const last_scan = { status: "pass", failed: 4, reason: null } as MandateDoc["last_scan"];
    expect(stateLines(doc({ last_scan }))).toEqual([
      "4 couldn't be judged at the last scan and will be tried again.",
    ]);
  });
  it("says nothing when all is well, and names shadow mode and unreadable verdicts", () => {
    expect(stateLines(doc())).toEqual([]);
    expect(stateLines(doc({ mode: "shadow" }))[0]).toMatch(/shadow mode/);
    expect(stateLines(doc({ verdict_error: "x" }))[0]).toMatch(/couldn't be read/);
    expect(stateLines(doc({ rows_error: "KeyError: x" }))[0]).toBe("The company list couldn't be built: KeyError: x");
  });
  it("keeps scan lines out of a desk with the gate off", () => {
    const last_scan = { status: "blocked", failed: 2, reason: "mandate gate: x" } as MandateDoc["last_scan"];
    expect(stateLines(doc({ mode: "off", last_scan }))).toEqual([GATE_OFF_LINE]);
  });
});

describe("row lists", () => {
  const rows = [
    row({ ticker: "LOW", status: "out", verdict: "out", score: 40 }),
    row({ ticker: "HIGH", status: "out", verdict: "out", score: 90 }),
    row({ ticker: "NAMED", status: "out", verdict: "out", score: 10, named_at_creation: true }),
    row({ ticker: "NOSCORE", status: "out", verdict: "out", score: null }),
    row({ ticker: "B1", verdict: "borderline", score: 50 }),
    row({ ticker: "B2", verdict: "borderline", score: 70 }),
    row({ ticker: "B3", verdict: "borderline", score: 99, override: { action: "in", note: "", at: null } }),
    row({ ticker: "OLD", override: { action: "out", note: "", at: null }, override_predates_dna: true, status: "out" }),
    row({ ticker: "ZPIN", pinned: true, on_board: true, status: "on_board" }),
    row({ ticker: "APIN", pinned: true, on_board: true, status: "on_board", override: { action: "in", note: "", at: null } }),
  ];
  const d = doc({ rows });
  it("lists the excluded: named at creation first, then best score first", () => {
    expect(excludedRows(d).map((r) => r.ticker)).toEqual(["NAMED", "HIGH", "OLD", "LOW", "NOSCORE"]);
  });
  it("lists borderline names without an override, best score first", () => {
    expect(borderlineRows(d).map((r) => r.ticker)).toEqual(["B2", "B1"]);
  });
  it("lists overrides and pins, with those from an earlier DNA first", () => {
    expect(overrideRows(d).map((r) => r.ticker)).toEqual(["OLD", "APIN", "B3", "ZPIN"]);
  });
  it("does not change the document", () => {
    const before = d.rows.map((r) => r.ticker).join();
    excludedRows(d);
    expect(d.rows.map((r) => r.ticker).join()).toBe(before);
  });
  it("flags a held name judged out", () => {
    expect(heldFlag(row({ held: true, status: "out" }))).toBe("held, judged out");
    expect(heldFlag(row({ held: true, status: "on_board" }))).toBeNull();
    expect(heldFlag(row({ held: false, status: "out" }))).toBeNull();
  });
});

describe("reason text", () => {
  it("shows the verdict's reason, else the override that put the name there", () => {
    expect(reasonText(row({ reason: "A bank." }))).toBe("A bank.");
    expect(reasonText(row({ reason: "", override: { action: "out", note: "", at: null } }))).toBe(
      "Counted as out by your override.",
    );
    expect(reasonText(row({ reason: "" }))).toBe("");
  });
});

describe("search answers", () => {
  const d = doc({
    rows: [
      row({ ticker: "OUT1", status: "out", verdict: "out", reason: "A bank, not AI." }),
      row({ ticker: "ON1", status: "on_board", on_board: true, verdict: "in" }),
      row({ ticker: "BELOW", status: "eligible_below_cutoff", verdict: "borderline", rank: 212 }),
      row({ ticker: "WAIT", status: "waiting", verdict: null, reason: "", rank: null }),
      row({ ticker: "OVR", status: "on_board", on_board: true, verdict: "out", override: { action: "in", note: "", at: null } }),
    ],
  });
  it("answers each status in the plan's words", () => {
    expect(searchAnswer(d, "OUT1")).toBe("OUT1 was judged out: A bank, not AI.");
    expect(searchAnswer(d, "ON1")).toBe("ON1 is on the watchlist (in).");
    expect(searchAnswer(d, "BELOW")).toBe(
      "BELOW fits the DNA (borderline) but ranks 212, below the watchlist's cutoff.",
    );
    expect(searchAnswer(d, "WAIT")).toBe("WAIT is waiting to be judged.");
    expect(searchAnswer(d, "ZZZ")).toBe(
      "ZZZ isn't among this desk's scored companies, so the gate can't help. The universe settings decide that.",
    );
  });
  it("ignores case and spaces, and answers nothing to an empty box", () => {
    expect(searchAnswer(d, "  out1 ")).toBe("OUT1 was judged out: A bank, not AI.");
    expect(searchAnswer(d, "  ")).toBe("");
  });
  it("appends the override", () => {
    expect(searchAnswer(d, "ovr")).toBe("OVR is on the watchlist (out). Your override counts it as in.");
  });
  it("handles a pinned name that has no verdict yet, and a name with no rank", () => {
    const p = doc({ rows: [row({ ticker: "PIN", status: "waiting", verdict: null, pinned: true, on_board: true })] });
    expect(searchAnswer(p, "pin")).toBe("PIN is on the watchlist (pinned).");
    const n = doc({ rows: [row({ ticker: "NR", rank: null })] });
    expect(searchAnswer(n, "nr")).toBe("NR fits the DNA (in) but didn't make the watchlist's cutoff.");
  });
});

describe("pass confirm", () => {
  it("states names, requests and cost", () => {
    expect(passConfirmText({ names: 2400, requests: 60, est_usd: 3.2, max_names: 3000, usd_left_today: 5, waiting_for_facts: 0 })).toBe(
      "Judge 2400 companies in 60 requests, about $3.20. Start?",
    );
  });
});

describe("bare off", () => {
  it("is true only with the gate off and no rows", () => {
    expect(isBareOff(doc({ mode: "off" }))).toBe(true);
    expect(isBareOff(doc({ mode: "off", rows: [row({})] }))).toBe(false);
    expect(isBareOff(doc())).toBe(false);
  });
});
