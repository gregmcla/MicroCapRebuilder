// Manual Sell for a held name with no live quote (delisted, bought out). Shared by
// Classic's ManualTradeFlow and Liquid Metal's ManualTradeWindow so both decide the
// same way. The server is the real gate: it refuses an entered price (409) whenever
// a live quote exists, and it only accepts one on a sell.
import { ApiError } from "../../lib/api";

/** True when the quote request failed because the server found no quote for the
 *  ticker (404), as opposed to a network or server failure. Only that case
 *  offers an owner-entered price; anything else stays blocked. */
export function isNoQuoteError(error: unknown): boolean {
  return error instanceof ApiError && error.status === 404;
}

/** The entered price per share as a number, or null when it isn't a usable price.
 *  The ledger stores cents, so it must round to at least one cent. */
export function parseEnteredPrice(raw: string): number | null {
  const text = raw.trim();
  if (!text) return null;
  const value = Number(text);
  if (!Number.isFinite(value)) return null;
  const cents = Math.round(value * 100) / 100;
  return cents >= 0.01 ? cents : null;
}

/** What the price field starts with: the position's last price on the books. */
export function lastKnownPrice(position: { current_price: number } | undefined): string {
  const price = position?.current_price;
  return price != null && Number.isFinite(price) && price > 0 ? price.toFixed(2) : "";
}

/** How many refreshes in a row couldn't price this holding, when the books say. */
export function failedRefreshes(
  staleAlerts: Record<string, number> | undefined,
  ticker: string,
): number {
  return staleAlerts?.[ticker] ?? 0;
}
