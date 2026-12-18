import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";
import { ApiError } from "../../../lib/api";
import type { PortfolioState } from "../../../lib/types";
import ManualTradeWindow, { ManualTradeReceipt, OwnerPriceReview, type TradeResult } from "../windows/ManualTradeWindow";

const dv = { ticker: "DV", shares: 7400, avg_cost_basis: 5, current_price: 4.2 };

function seeded(ticker: string | null, error: Error | null) {
  // retryOnMount off so the seeded failure is what renders, not a fresh fetch.
  const qc = new QueryClient({ defaultOptions: { queries: { retryOnMount: false } } });
  qc.setQueryData(["cr", "state", "max"], {
    cash: 12000,
    positions: [dv],
    stale_alerts: { DV: 6 },
  } as unknown as PortfolioState);
  if (ticker && error) {
    const key = ["cr", "candidate-quote", "max", ticker];
    qc.getQueryCache()
      .build(qc, { queryKey: key, queryFn: () => Promise.reject(error) })
      .setState({ status: "error", error, errorUpdatedAt: Date.now(), fetchStatus: "idle", fetchFailureCount: 1 } as never);
  }
  return qc;
}

function render(side: "buy" | "sell", ticker: string | null, error: Error | null) {
  return renderToStaticMarkup(
    <QueryClientProvider client={seeded(ticker, error)}>
      <ManualTradeWindow pid="max" name="MAX" initialSide={side} initialTicker={ticker} onBack={() => {}} />
    </QueryClientProvider>,
  );
}

const noQuote = new ApiError("Could not fetch price for DV", 404);

describe("Liquid Metal Manual Sell with no live quote", () => {
  it("offers the owner's price instead of the dead end", () => {
    const html = render("sell", "DV", noQuote);
    expect(html).toContain("No Live Quote For DV");
    expect(html).toContain("enter the price per share you received, or the last price, to close it");
    expect(html).toContain("Price Per Share");
    expect(html).toContain('value="4.20"');
    expect(html).toContain("Last Price On The Books: $4.20, Unpriced For 6 Refreshes In A Row");
    expect(html).not.toContain("Can’t Continue");
    expect(html).toContain("The fill uses the price you entered.");
  });

  it("keeps Buy blocked when the quote fails", () => {
    const html = render("buy", "DV", noQuote);
    expect(html).toContain("Quote Unavailable, So This Trade Can’t Continue");
    expect(html).not.toContain("Price Per Share");
  });

  it("does not offer a price when the quote failed for another reason", () => {
    const html = render("sell", "DV", new ApiError("boom", 500));
    expect(html).toContain("Quote Unavailable, So This Trade Can’t Continue");
    expect(html).not.toContain("Price Per Share");
  });

  it("review says the price was entered by the owner, with total proceeds", () => {
    const html = renderToStaticMarkup(<OwnerPriceReview ticker="DV" shares={7400} price={3.25} total={24050} />);
    expect(html).toContain("There’s no live quote for DV");
    expect(html).toContain("a price you entered");
    expect(html).toContain("$3.25 a share");
    expect(html).toContain("$24,050.00 in total");
  });

  it("the receipt shows the entered price and where it came from", () => {
    const result: TradeResult = {
      side: "sell", transaction_id: "abc123", ticker: "DV", shares: 7400, price: 3.25, total_value: 24050,
      remaining_shares: 0, partial: false, price_source: "operator", message: "Sold 7400 shares of DV @ $3.25",
    };
    const html = renderToStaticMarkup(<ManualTradeReceipt pid="max" result={result} onAnother={() => {}} />);
    expect(html).toContain("7,400 DV At $3.25");
    expect(html).toContain("Entered By You, No Live Quote");
    const market = renderToStaticMarkup(
      <ManualTradeReceipt pid="max" result={{ ...result, price_source: "market" }} onAnother={() => {}} />,
    );
    expect(market).not.toContain("Entered By You");
  });
});
