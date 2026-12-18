import { describe, expect, it } from "vitest";
import { ApiError } from "../../../lib/api";
import { failedRefreshes, isNoQuoteError, lastKnownPrice, parseEnteredPrice } from "../manualSell";

describe("manual sell without a live quote", () => {
  it("offers an entered price only when the server said there is no quote", () => {
    expect(isNoQuoteError(new ApiError("Could not fetch price for DV", 404))).toBe(true);
    expect(isNoQuoteError(new ApiError("boom", 500))).toBe(false);
    expect(isNoQuoteError(new Error("Failed to fetch"))).toBe(false);
    expect(isNoQuoteError(null)).toBe(false);
  });

  it("accepts a price of at least one cent and rounds to the cent", () => {
    expect(parseEnteredPrice("3.25")).toBe(3.25);
    expect(parseEnteredPrice(" 3.256 ")).toBe(3.26);
    expect(parseEnteredPrice("0.01")).toBe(0.01);
    for (const bad of ["", "  ", "0", "-1", "0.004", "abc", "NaN", "Infinity"]) {
      expect(parseEnteredPrice(bad)).toBeNull();
    }
  });

  it("starts from the position's last price", () => {
    expect(lastKnownPrice({ current_price: 4.2 })).toBe("4.20");
    expect(lastKnownPrice({ current_price: 0 })).toBe("");
    expect(lastKnownPrice(undefined)).toBe("");
  });

  it("reads failed refreshes for a ticker", () => {
    expect(failedRefreshes({ DV: 6 }, "DV")).toBe(6);
    expect(failedRefreshes({ DV: 6 }, "ABC")).toBe(0);
    expect(failedRefreshes(undefined, "DV")).toBe(0);
  });
});
