/** Series for the desk header chart. Session ranges chain each day's P&L so a
 *  deposit is never drawn as return (the Home card rule); 1D is the latest
 *  session's 5-minute equity against the prior close. */

import type { EquityCurveDoc, EquityIntradayDoc } from "../lib/types";

export type ChartRange = "1D" | "1W" | "1M" | "3M" | "YTD" | "ALL";

export const CHART_RANGES: Array<{ key: ChartRange; label: string }> = [
  { key: "1D", label: "1D" },
  { key: "1W", label: "1W" },
  { key: "1M", label: "1M" },
  { key: "3M", label: "3M" },
  { key: "YTD", label: "YTD" },
  { key: "ALL", label: "All" },
];

export interface ChartSeries {
  /** Percent from the range's starting equity, first value 0. */
  values: number[];
  changePct: number;
  changeUsd: number;
}

function localIso(day: Date): string {
  const month = String(day.getMonth() + 1).padStart(2, "0");
  return `${day.getFullYear()}-${month}-${String(day.getDate()).padStart(2, "0")}`;
}

/** The first row of a range is its base: the session before the range opens
 *  (Jan 1 for YTD, a month or three back), or the desk's first session. */
export function sessionSeries(
  points: EquityCurveDoc["points"] | undefined,
  range: Exclude<ChartRange, "1D">,
  today: Date = new Date(),
): ChartSeries | null {
  const rows = (points ?? []).filter((p) => Number.isFinite(p.total_equity) && p.total_equity > 0);
  if (rows.length < 2) return null;
  let start = 0;
  if (range === "1W") {
    start = Math.max(0, rows.length - 6);
  } else if (range !== "ALL") {
    const from = new Date(today.getFullYear(), today.getMonth(), today.getDate());
    if (range === "1M") from.setMonth(from.getMonth() - 1);
    else if (range === "3M") from.setMonth(from.getMonth() - 3);
    else from.setMonth(0, 1);
    const firstIn = rows.findIndex((row) => row.date >= localIso(from));
    start = firstIn === -1 ? rows.length - 1 : Math.max(0, firstIn - 1);
  }
  const slice = rows.slice(start);
  if (slice.length < 2) return null;
  let index = 1;
  let changeUsd = 0;
  const values = [0];
  for (const row of slice.slice(1)) {
    const pnl = row.day_pnl ?? 0;
    const prior = row.total_equity - pnl;
    if (prior > 0) index *= 1 + pnl / prior;
    changeUsd += pnl;
    values.push((index - 1) * 100);
  }
  return { values, changePct: values[values.length - 1], changeUsd };
}

export function intradaySeries(
  points: EquityIntradayDoc["points"] | undefined,
  priorClose: number,
): ChartSeries | null {
  const rows = (points ?? []).filter((p) => Number.isFinite(p.equity) && p.equity > 0);
  if (rows.length < 2) return null;
  const base = priorClose > 0 ? priorClose : rows[0].equity;
  const values = [0, ...rows.map((row) => (row.equity / base - 1) * 100)];
  const last = rows[rows.length - 1].equity;
  return { values, changePct: values[values.length - 1], changeUsd: last - base };
}
