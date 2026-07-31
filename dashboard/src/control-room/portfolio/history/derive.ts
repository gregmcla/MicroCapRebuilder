import type { ClosedTrade, Snapshot } from "../../../lib/types";

export type HistoryRange = "1M" | "3M" | "YTD" | "ALL";

export function filterSnapshots(
  snapshots: readonly Snapshot[],
  range: HistoryRange,
): Snapshot[] {
  const sorted = [...snapshots].sort((a, b) => a.date.localeCompare(b.date));
  if (range === "ALL" || !sorted.length) return sorted;
  const end = new Date(`${sorted[sorted.length - 1].date}T12:00:00Z`);
  if (!Number.isFinite(end.getTime())) return sorted;
  if (range === "YTD") {
    return sorted.filter((snapshot) => {
      const date = new Date(`${snapshot.date}T12:00:00Z`);
      return Number.isFinite(date.getTime()) && date.getUTCFullYear() === end.getUTCFullYear();
    });
  }
  const days = range === "1M" ? 30 : 90;
  const cutoff = end.getTime() - days * 864e5;
  return sorted.filter((snapshot) => {
    const timestamp = new Date(`${snapshot.date}T12:00:00Z`).getTime();
    return Number.isFinite(timestamp) && timestamp >= cutoff;
  });
}

export function snapshotFacts(
  snapshots: readonly Snapshot[],
  startingCapital: number | null | undefined,
): {
  start: number | null;
  current: number | null;
  peak: number | null;
  peakDate: string | null;
  returnPct: number | null;
  maxDrawdownPct: number | null;
} {
  const sorted = filterSnapshots(snapshots, "ALL");
  if (!sorted.length) {
    return {
      start: startingCapital && startingCapital > 0 ? startingCapital : null,
      current: null,
      peak: null,
      peakDate: null,
      returnPct: null,
      maxDrawdownPct: null,
    };
  }
  const start =
    startingCapital && startingCapital > 0 ? startingCapital : sorted[0].total_equity;
  const current = sorted[sorted.length - 1].total_equity;
  let peak = -Infinity;
  let peakDate: string | null = null;
  let runningPeak = -Infinity;
  let maxDrawdownPct = 0;
  for (const snapshot of sorted) {
    if (snapshot.total_equity > peak) {
      peak = snapshot.total_equity;
      peakDate = snapshot.date;
    }
    runningPeak = Math.max(runningPeak, snapshot.total_equity);
    if (runningPeak > 0) {
      maxDrawdownPct = Math.min(
        maxDrawdownPct,
        ((snapshot.total_equity - runningPeak) / runningPeak) * 100,
      );
    }
  }
  return {
    start,
    current,
    peak,
    peakDate,
    returnPct: start > 0 ? ((current - start) / start) * 100 : null,
    maxDrawdownPct,
  };
}

export function sortClosedTrades(trades: readonly ClosedTrade[]): ClosedTrade[] {
  return [...trades].sort(
    (a, b) =>
      new Date(`${b.exit_date}T12:00:00Z`).getTime() -
      new Date(`${a.exit_date}T12:00:00Z`).getTime(),
  );
}

export function rebaseSeries(values: readonly number[]): number[] {
  if (values.length < 2 || !Number.isFinite(values[0]) || values[0] === 0) return [];
  return values.map((value) => (value / values[0]) * 100);
}
