import { describe, expect, it } from "vitest";
import type { WatchlistCandidate } from "../../../../lib/types";
import {
  candidateRank,
  freshnessAge,
  sortWatchlist,
  unmatchedSearchNames,
  watchlistFreshness,
} from "../derive";

const rows = [
  { ticker: "BBB", score: 80, blended: 81, score_delta: -2 },
  { ticker: "AAA", score: 70, blended: 88, score_delta: 5 },
  { ticker: "CCC", score: 90, score_delta: null },
] as WatchlistCandidate[];

describe("Watchlist derivations", () => {
  it("sorts by blended rank, score delta, or ticker without mutating input", () => {
    expect(sortWatchlist(rows).map((row) => row.ticker)).toEqual(["CCC", "AAA", "BBB"]);
    expect(sortWatchlist(rows, "delta").map((row) => row.ticker)).toEqual(["AAA", "BBB", "CCC"]);
    expect(sortWatchlist(rows, "ticker").map((row) => row.ticker)).toEqual(["AAA", "BBB", "CCC"]);
    expect(rows[0].ticker).toBe("BBB");
  });

  it("distinguishes never-run, current, stale, and invalid scans", () => {
    const now = Date.UTC(2026, 6, 30, 12);
    expect(watchlistFreshness(null, now).state).toBe("never");
    expect(watchlistFreshness("2026-07-30T11:00:00Z", now).state).toBe("current");
    expect(watchlistFreshness("2026-07-28T11:00:00Z", now).state).toBe("stale");
    expect(watchlistFreshness("bad-date", now).state).toBe("invalid");
  });

  it("formats freshness and derives stable rank", () => {
    expect(freshnessAge(90 * 60000)).toBe("1h old");
    expect(candidateRank(rows, "aaa")).toBe(2);
    expect(candidateRank(rows, "ZZZ")).toBeNull();
  });
});

describe("Unmatched screener search names", () => {
  it("names every miss in one plain line, and nothing when all matched", () => {
    expect(
      unmatchedSearchNames({
        translated: [{ kind: "sector", given: "Financials", yahoo: ["Financial Services"] }],
        unmatched: [
          { kind: "industry", given: "Payroll & HR Services" },
          { kind: "industry", given: "Power Infrastructure" },
        ],
      }),
    ).toBe("These search names matched nothing on Yahoo: Payroll & HR Services, Power Infrastructure");
    expect(unmatchedSearchNames({ translated: [], unmatched: [] })).toBeNull();
    expect(unmatchedSearchNames(null)).toBeNull();
    expect(unmatchedSearchNames(undefined)).toBeNull();
  });
});
