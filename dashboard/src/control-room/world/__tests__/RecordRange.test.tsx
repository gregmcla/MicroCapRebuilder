// Record's chart and History's chart read the whole snapshot history. /state carries only the last 30
// sessions, which made the 3M, 6M and All ranges show the same 30 days.
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import type { ReactElement } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { beforeEach, describe, expect, it, vi } from "vitest";
import HistoryView from "../../portfolio/history/HistoryView";
import { shortDate } from "../sections/text";
import RecordTab from "../sections/RecordTab";

const done = (data: unknown) => ({ data, isLoading: false, isError: false, error: null, refetch: () => {} });
let override: Record<string, unknown> = {};

vi.mock("../../lib/hooks", async (importOriginal) => {
  const real = await importOriginal<typeof import("../../lib/hooks")>();
  const out: Record<string, unknown> = { ...real };
  for (const key of Object.keys(real)) {
    if (key.startsWith("use")) out[key] = () => (key in override ? override[key] : done(undefined));
  }
  return out;
});

const html = (node: ReactElement) => renderToStaticMarkup(<QueryClientProvider client={new QueryClient()}>{node}</QueryClientProvider>);
const text = (s: string) => s.replace(/<[^>]+>/g, " ").replace(/\s+/g, " ").trim();

// One session per calendar day, 2026-03-01 to 2026-12-18.
const all: Array<{ date: string; cash: number; positions_value: number; total_equity: number; day_pnl: number; day_pnl_pct: number; benchmark_value: number | null }> = [];
for (let t = Date.UTC(2026, 2, 1), i = 0; t <= Date.UTC(2026, 11, 18); t += 864e5, i++) {
  all.push({ date: new Date(t).toISOString().slice(0, 10), cash: 1, positions_value: 1, total_equity: 100_000 + i * 50, day_pnl: 50, day_pnl_pct: 0.05, benchmark_value: null });
}
const last30 = all.slice(-30);

beforeEach(() => {
  override = {
    useDeskState: done({ snapshots: last30, transactions: [], starting_capital: 100_000 }),
    useSnapshotHistory: done(all),
  };
});

describe("Record chart ranges", () => {
  it("starts the default 3M chart three months back, not at the 30 sessions /state carries", () => {
    const t = text(html(<RecordTab pid="max" hue="#fff" />));
    expect(t).toContain(shortDate("2026-09-18"));
    expect(t).not.toContain(shortDate(last30[0].date) + " High");
  });

  it("falls back to the 30 sessions only while the full history has not arrived", () => {
    override = { ...override, useSnapshotHistory: done(undefined) };
    const t = text(html(<RecordTab pid="max" hue="#fff" />));
    expect(t).toContain(shortDate(last30[0].date));
  });
});

describe("Classic history ranges", () => {
  it("measures peak and the 3M window over the whole history", () => {
    const t = text(html(<HistoryView pid="max" />));
    // Peak equity is the last session (+50 a day): only the whole history reaches it from March.
    expect(t).toContain("2026-12-18");
    expect(t).toContain("91 book records in the last 3M");
  });
});
