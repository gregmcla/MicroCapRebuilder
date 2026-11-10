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
export function watchlistFreshness(
  lastScanned: string | null | undefined,
  now = Date.now(),
  staleAfterMs = 24 * 60 * 60 * 1000,
): { state: WatchlistFreshness; ageMs: number | null } {
  if (!lastScanned) return { state: "never", ageMs: null };
  const timestamp = new Date(lastScanned).getTime();
  if (!Number.isFinite(timestamp)) return { state: "invalid", ageMs: null };
  const ageMs = Math.max(0, now - timestamp);
  return { state: ageMs > staleAfterMs ? "stale" : "current", ageMs };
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
