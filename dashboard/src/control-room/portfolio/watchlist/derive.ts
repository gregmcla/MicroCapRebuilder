import type { ScreenerNames, WatchlistCandidate } from "../../../lib/types";

/** The one plain line for screener names Yahoo did not recognise, or null.
 * Shared by the Watchlist (both views), the Hiring Desk (both views). */
export function unmatchedSearchNames(names: ScreenerNames | null | undefined): string | null {
  const given = (names?.unmatched ?? []).map((item) => item.given).filter(Boolean);
  return given.length ? `These search names matched nothing on Yahoo: ${given.join(", ")}` : null;
}

export type WatchlistFreshness = "never" | "current" | "stale" | "invalid";

export function sortWatchlist(
  candidates: readonly WatchlistCandidate[],
  sort: "rank" | "delta" | "ticker" = "rank",
): WatchlistCandidate[] {
  return [...candidates].sort((a, b) => {
    if (sort === "ticker") return a.ticker.localeCompare(b.ticker);
    if (sort === "delta") return (b.score_delta ?? -Infinity) - (a.score_delta ?? -Infinity);
    return (b.blended ?? b.score) - (a.blended ?? a.score);
  });
}
/** Milliseconds between two instants that fall on market days (Monday to Friday, Eastern time).
 *  A weekend is not time in which a scan was due, so it does not age a watchlist. Holidays are not modelled. */
export function marketDayMs(fromMs: number, toMs: number): number {
  if (!(toMs > fromMs)) return 0;
  // A month or more is past any freshness threshold whatever the weekdays.
  if (toMs - fromMs > 30 * 864e5) return toMs - fromMs;
  const HOUR = 36e5;
  const weekdayEt = (ms: number) =>
    new Date(ms).toLocaleDateString("en-US", { timeZone: "America/New_York", weekday: "short" });
  let total = 0;
  let cursor = fromMs;
  while (cursor < toMs) {
    // Eastern midnight always falls on a whole UTC hour, so a segment inside one hour never spans two days.
    const end = Math.min((Math.floor(cursor / HOUR) + 1) * HOUR, toMs);
    const day = weekdayEt(cursor);
    if (day !== "Sat" && day !== "Sun") total += end - cursor;
    cursor = end;
  }
  return total;
}

export function watchlistFreshness(
  lastScanned: string | null | undefined,
  now = Date.now(),
  staleAfterMs = 24 * 60 * 60 * 1000,
): { state: WatchlistFreshness; ageMs: number | null } {
  if (!lastScanned) return { state: "never", ageMs: null };
  const timestamp = new Date(lastScanned).getTime();
  if (!Number.isFinite(timestamp)) return { state: "invalid", ageMs: null };
  const ageMs = Math.max(0, now - timestamp);
  // Stale means more than a day of market time has passed, so Friday's scan is not stale on Monday morning.
  return { state: marketDayMs(timestamp, now) > staleAfterMs ? "stale" : "current", ageMs };
}

/** The score a watchlist row ranks by, and its name. `score` is the raw factor composite from the
 *  scan; `blended` is that plus 0.3 of its change since the last scan, and is what orders the board. */
export function displayScore(candidate: { score: number; blended?: number | null }): {
  value: number;
  label: "Blended score" | "Raw score";
} {
  return candidate.blended != null
    ? { value: candidate.blended, label: "Blended score" }
    : { value: candidate.score, label: "Raw score" };
}

export function freshnessAge(ageMs: number | null): string {
  if (ageMs == null) return "age unavailable";
  const minutes = Math.floor(ageMs / 60000);
  if (minutes < 60) return `${minutes}m old`;
  const hours = Math.floor(minutes / 60);
  return hours < 48 ? `${hours}h old` : `${Math.floor(hours / 24)}d old`;
}

export function candidateRank(
  candidates: readonly WatchlistCandidate[],
  ticker: string,
): number | null {
  const index = sortWatchlist(candidates).findIndex(
    (candidate) => candidate.ticker.toUpperCase() === ticker.toUpperCase(),
  );
  return index < 0 ? null : index + 1;
}
