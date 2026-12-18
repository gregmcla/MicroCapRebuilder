import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";
import { ApiError } from "../../../lib/api";
import type { PortfolioState } from "../../../lib/types";
import ManualTradeFlow, { ManualTradeReceipt, OwnerPriceReview, type TradeResult } from "../ManualTradeFlow";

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
      <ManualTradeFlow pid="max" portfolioName="MAX" initialSide={side} initialTicker={ticker} />
    </QueryClientProvider>,
  );
}

const noQuote = new ApiError("Could not fetch price for DV", 404);

describe("Classic Manual Sell with no live quote", () => {
  it("offers the owner's price instead of the dead end", () => {
    const html = render("sell", "DV", noQuote);
    expect(html).toContain("There’s no live quote for DV");
    expect(html).toContain("enter the price per share you received, or the last price, to close it");
    expect(html).toContain("Price per share");
    expect(html).toContain('value="4.20"');
    expect(html).toContain("Last price on the books: $4.20, unpriced for 6 refreshes in a row.");
    expect(html).not.toContain("confirmation is blocked");
    expect(html).toContain("7,400 held");
    expect(html).toContain("Starts at the last price. Change it to what you received.");
    expect(html).toContain("Final fill uses the price you entered.");
  });

  it("keeps Buy blocked when the quote fails", () => {
    const html = render("buy", "DV", noQuote);
    expect(html).toContain("Quote unavailable — confirmation is blocked.");
    expect(html).not.toContain("Price per share");
    expect(html).not.toContain("enter the price per share");
  });

  it("does not offer a price when the quote failed for another reason", () => {
    const html = render("sell", "DV", new ApiError("boom", 500));
    expect(html).toContain("Quote unavailable — confirmation is blocked.");
    expect(html).not.toContain("Price per share");
  });

  it("review says the price was entered by the owner, with total proceeds", () => {
    const html = renderToStaticMarkup(<OwnerPriceReview ticker="DV" shares={7400} price={3.25} total={24050} />);
    expect(html).toContain("There is no live quote for DV");
    expect(html).toContain("the price you entered");
    expect(html).toContain("$3.25 a share");
    expect(html).toContain("$24,050.00");
  });

  it("the receipt shows the entered price and where it came from", () => {
    const result: TradeResult = {
      side: "sell", transaction_id: "abc123", ticker: "DV", shares: 7400, price: 3.25, total_value: 24050,
      remaining_shares: 0, partial: false, price_source: "operator", message: "Sold 7400 shares of DV @ $3.25",
    };
    const html = renderToStaticMarkup(<ManualTradeReceipt pid="max" result={result} onAnother={() => {}} />);
    expect(html).toContain("7,400 DV @ $3.25");
    expect(html).toContain("Entered by you, no live quote");
    const market = renderToStaticMarkup(
      <ManualTradeReceipt pid="max" result={{ ...result, price_source: "market" }} onAnother={() => {}} />,
    );
    expect(market).not.toContain("Entered by you");
  });
});
