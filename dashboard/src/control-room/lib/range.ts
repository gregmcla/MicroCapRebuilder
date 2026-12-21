/** Date-based chart ranges. A range counts calendar time back from the latest
 *  session, never a number of rows: rows are sparse for some desks (a desk that
 *  stopped snapshotting keeps its last rows forever), so "the last 22 rows" can
 *  reach months behind a 1M label. */

export type RangeKey = "1M" | "3M" | "6M" | "1Y" | "ALL";

const MONTHS: Record<Exclude<RangeKey, "ALL">, number> = { "1M": 1, "3M": 3, "6M": 6, "1Y": 12 };

/** ISO date `months` calendar months before `end` (YYYY-MM-DD), clamped to the month's last day. */
export function monthsBefore(end: string, months: number): string {
  const [y, m, d] = end.slice(0, 10).split("-").map(Number);
  const first = new Date(Date.UTC(y, m - 1 - months, 1));
  const last = new Date(Date.UTC(first.getUTCFullYear(), first.getUTCMonth() + 1, 0)).getUTCDate();
  return new Date(Date.UTC(first.getUTCFullYear(), first.getUTCMonth(), Math.min(d, last))).toISOString().slice(0, 10);
}

/** The first date a range shows, measured back from `end`; null for All. */
export function rangeStart(end: string, range: RangeKey): string | null {
  return range === "ALL" ? null : monthsBefore(end, MONTHS[range]);
}

/** Rows inside the range, oldest first as given. `end` defaults to the last row's date. */
export function sliceByRange<T extends { date: string }>(rows: readonly T[], range: RangeKey, end?: string): T[] {
  if (range === "ALL" || !rows.length) return [...rows];
  const last = end ?? rows.reduce((a, r) => (r.date > a ? r.date : a), rows[0].date);
  const from = rangeStart(last, range) as string;
  return rows.filter((r) => r.date >= from && r.date <= last);
}
