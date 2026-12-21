import { describe, expect, it } from "vitest";
import type { WatchlistCandidate } from "../../../../lib/types";
import {
  candidateRank,
  freshnessAge,
  marketDayMs,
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

  it("does not age a watchlist over a weekend", () => {
    // Friday 6:30 ET scan (11:30 UTC). Monday 6:00 ET is ~71h of wall time but ~23.5h of market time.
    const fridayScan = "2026-12-18T11:30:00Z";
    const mondayEarly = Date.UTC(2026, 11, 21, 11, 0);
    expect(watchlistFreshness(fridayScan, mondayEarly).state).toBe("current");
    expect(watchlistFreshness(fridayScan, mondayEarly).ageMs).toBe(mondayEarly - Date.parse(fridayScan));
    // Monday 10:00 ET, the 6:30 scan has not landed: a day of market time has passed.
    expect(watchlistFreshness(fridayScan, Date.UTC(2026, 11, 21, 15, 0)).state).toBe("stale");
    // Midweek is unchanged: a Tuesday scan is stale by Thursday.
    expect(watchlistFreshness("2026-12-15T11:30:00Z", Date.UTC(2026, 11, 17, 16, 0)).state).toBe("stale");
    // A scan on a Saturday (catch-up) is current on Sunday.
    expect(watchlistFreshness("2026-12-19T15:00:00Z", Date.UTC(2026, 11, 20, 20, 0)).state).toBe("current");
  });

  it("counts only market days between two instants", () => {
    const fri2300 = Date.UTC(2026, 11, 19, 4, 0); // Friday 23:00 ET
    const mon0100 = Date.UTC(2026, 11, 21, 6, 0); // Monday 01:00 ET
    expect(marketDayMs(fri2300, mon0100)).toBe(2 * 36e5);
    expect(marketDayMs(mon0100, fri2300)).toBe(0);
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
