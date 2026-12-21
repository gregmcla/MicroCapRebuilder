// A source that has not answered is neither empty nor "unavailable". Each pane below renders with every
// query loading, and must show a reading line and none of its empty-state, zero or "missing" words.
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import type { ReactElement } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { beforeEach, describe, expect, it, vi } from "vitest";
import HistoryView from "../../portfolio/history/HistoryView";
import LearningView from "../../intelligence/LearningView";
import OperationsLedger from "../../operations/OperationsLedger";
import WatchlistView from "../../portfolio/watchlist/WatchlistView";
import OperationsWindow from "../../world/OperationsWindow";
import PmTab from "../../world/sections/PmTab";
import RecordTab from "../../world/sections/RecordTab";
import WatchlistTab from "../../world/sections/WatchlistTab";

const LOADING = { data: undefined, isLoading: true, isError: false, error: null, refetch: () => {} };
const done = (data: unknown) => ({ data, isLoading: false, isError: false, error: null, refetch: () => {} });
let override: Record<string, unknown> = {};

vi.mock("../hooks", async (importOriginal) => {
  const real = await importOriginal<typeof import("../hooks")>();
  const out: Record<string, unknown> = { ...real };
  for (const key of Object.keys(real)) {
    if (key.startsWith("use")) out[key] = () => (key in override ? override[key] : LOADING);
  }
  return out;
});

const html = (node: ReactElement, client = new QueryClient()) =>
  renderToStaticMarkup(<QueryClientProvider client={client}>{node}</QueryClientProvider>);
const text = (s: string) => s.replace(/<[^>]+>/g, " ").replace(/\s+/g, " ").trim();
const desks = [{ id: "max", name: "Max", equity: 1, day: 0, dayLabel: "", note: null, signal: null, dim: false, hue: "#fff", text: "#fff", positions: [], candidates: [] }];

describe("loading is not a fact", () => {
  beforeEach(() => {
    override = {};
  });

  it("PM tab: no 'no DNA', no memory verdict, no 'not set' while the desk settings load", () => {
    const t = text(html(<PmTab pid="max" onSettings={() => {}} />));
    expect(t).toContain("Loading the Strategy DNA");
    expect(t).not.toContain("No Strategy DNA is written");
    expect(t).not.toContain("Not Set");
    expect(t).not.toMatch(/\b(On|Off) Memory\b/);
    expect(t).not.toContain("No factor learning yet");
    const memory = html(<PmTab pid="max" onSettings={() => {}} />).match(/<b[^>]*>([^<]*)<\/b><span>Memory<\/span>/);
    expect(memory?.[1]).toBe("Loading…");
  });

  it("PM tab: resolved settings with no DNA say so, and memory shows its real value", () => {
    override = { usePortfolioConfig: done({ memory_enabled: false, strategy_dna: "" }), useDeskState: done({}), usePmModels: done({ models: [] }), useFactorEfficacy: done({ factors: {} }), useIntelligenceBrief: done({}) };
    const h = html(<PmTab pid="max" onSettings={() => {}} />);
    expect(text(h)).toContain("No Strategy DNA is written for this desk.");
    expect(h).toMatch(/<b[^>]*>Off<\/b><span>Memory<\/span>/);
    expect(text(h)).toContain("No factor learning yet.");
  });

  it("Learning: no zero attribution count, no 'no ticker' and no empty factor table while loading", () => {
    const t = text(html(<LearningView pid="max" />));
    expect(t).toContain("Reading the factor record");
    expect(t).not.toContain("0 closed trades");
    expect(t).not.toContain("No ticker");
    expect(t).not.toContain("No position is available");
    expect(t).not.toContain("No factor learning yet");
  });

  it("Learning: a resolved empty factor record says so", () => {
    override = { useDeskState: done({ positions: [] }), useIntelligenceBrief: done({ factor_summary: { factors: [], total_analyzed_trades: 0 } }), useFactorEfficacy: done({ factors: {} }), useDnaProfile: done(undefined) };
    const t = text(html(<LearningView pid="max" />));
    expect(t).toContain("No factor learning yet.");
    expect(t).toContain("0 closed trades in attribution source");
  });

  it("Classic history: no 'Unavailable' facts and no empty snapshot copy while loading", () => {
    const t = text(html(<HistoryView pid="max" />));
    expect(t).not.toContain("Unavailable");
    expect(t).not.toContain("No historical snapshots");
    expect(t).not.toContain("No multi-session history");
    expect(t).not.toMatch(/\b0 (closed|book) records/);
    expect(t).toContain("Reading…");
  });

  it("Classic watchlist: no 'no scan recorded' while the scan status loads", () => {
    const t = text(html(<WatchlistView pid="max" />));
    expect(t).toContain("Reading the scan record");
    expect(t).not.toContain("No scan recorded");
    expect(t).not.toContain("Last-completed time unavailable");
  });

  it("New-view watchlist: same", () => {
    const t = text(html(<WatchlistTab pid="max" name="Max" />));
    expect(t).not.toContain("No Scan Recorded");
  });

  it("Classic operations ledger: no 'unavailable', zero count or 'no records' while loading", () => {
    const t = text(html(<OperationsLedger pid={null} />));
    expect(t).not.toMatch(/UNAVAILABLE|missing|no maintenance completion/);
    expect(t).not.toContain("No records match");
    expect(t).not.toContain("No scan-health record");
    expect(t).toContain("Reading the records");
  });

  it("Classic operations ledger: a resolved empty ledger says so", () => {
    override = { useSystemEvents: done([]), useSystemLogs: done({ days: [] }), useOperatorHealth: done(undefined), useFleetHealth: done(undefined), useMarketView: done(undefined) };
    const t = text(html(<OperationsLedger pid={null} />));
    expect(t).toContain("No records match this scope and stream.");
  });

  it("New-view operations: no all-clear, no empty record while loading", () => {
    const t = text(html(<OperationsWindow desks={desks} obligations={[]} onClose={() => {}} />));
    expect(t).not.toContain("Nothing needs attention");
    expect(t).not.toContain("scanned clean");
    expect(t).not.toContain("Journal health source missing");
    expect(t).not.toContain("Not Recorded");
    expect(t).not.toContain("Last 0 Days");
    expect(t).toContain("Reading…");
  });

  it("New-view operations: resolved with nothing to flag says so", () => {
    override = { useObligations: done({ items: [] }), useStatusVector: done({ desks: [] }), useOperatorHealth: done(undefined), useFleetHealth: done(undefined), useMarketView: done(undefined), useSystemLogs: done({ days: [] }) };
    const t = text(html(<OperationsWindow desks={desks} obligations={[]} onClose={() => {}} />));
    expect(t).toContain("Nothing needs attention.");
  });

  it("Desk record: no 'nothing matches' while a source is still loading", () => {
    const t = text(html(<RecordTab pid="max" hue="#fff" />));
    expect(t).toContain("Reading the record");
    expect(t).not.toContain("Nothing in the record matches this");
    expect(t).not.toContain("No multi-session history");
    expect(t).not.toContain("0 Sessions");
  });

  it("Desk record: a resolved empty desk says so", () => {
    override = { useDeskState: done({ snapshots: [], transactions: [] }), usePerformance: done({}), useTradeReviews: done({ trades: [] }), useDecisionsRecent: done([]), useJournal: done({ versions: [], content: "", total_versions: 0 }) };
    const client = new QueryClient();
    client.setQueryData(["cr", "events", 240], []);
    const t = text(html(<RecordTab pid="max" hue="#fff" />, client));
    expect(t).toContain("Nothing in the record matches this.");
    expect(t).not.toContain("Reading the record");
  });
});
