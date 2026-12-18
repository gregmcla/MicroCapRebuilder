import { useState } from "react";
import { useMutation, useQueryClient } from "@tanstack/react-query";
import ContextDrawer from "../shell/ContextDrawer";
import { useCandidateQuote, useDeskState } from "../lib/hooks";
import { crApi } from "../lib/api";
import { usd } from "../lib/format";
import { failedRefreshes, isNoQuoteError, lastKnownPrice, parseEnteredPrice } from "../lib/manualSell";
import { to, type ManualTradeSide } from "../router";

export type TradeResult =
  | {
      side: "buy";
      transaction_id: string;
      ticker: string;
      shares: number;
      price: number;
      total_value: number;
      stop_loss: number;
      take_profit: number;
      remaining_cash: number;
      message: string;
    }
  | {
      side: "sell";
      transaction_id: string;
      ticker: string;
      shares: number;
      price: number;
      total_value: number;
      remaining_shares: number;
      partial: boolean;
      price_source: "market" | "operator";
      message: string;
    };

function quoteAge(value: string | undefined): string {
  if (!value) return "Freshness unavailable";
  const parsed = new Date(value);
  if (Number.isNaN(parsed.getTime())) return value;
  const seconds = Math.max(0, Math.floor((Date.now() - parsed.getTime()) / 1000));
  return seconds < 60 ? `${seconds}s old` : `${Math.floor(seconds / 60)}m old`;
}

async function refreshAfterTrade(
  queryClient: ReturnType<typeof useQueryClient>,
  pid: string,
  ticker: string,
) {
  await Promise.all([
    queryClient.invalidateQueries({ queryKey: ["cr", "state", pid] }),
    queryClient.invalidateQueries({ queryKey: ["cr", "overview"] }),
    queryClient.invalidateQueries({ queryKey: ["cr", "status-vector"] }),
    queryClient.invalidateQueries({ queryKey: ["cr", "risk", pid] }),
    queryClient.invalidateQueries({ queryKey: ["cr", "warnings", pid] }),
    queryClient.invalidateQueries({ queryKey: ["cr", "lineage", pid, ticker] }),
    queryClient.invalidateQueries({ queryKey: ["cr", "lineage-summary", pid, ticker] }),
    queryClient.invalidateQueries({ queryKey: ["cr", "trade-reviews", pid] }),
    queryClient.invalidateQueries({ queryKey: ["cr", "operations"] }),
  ]);
}

export function ManualTradeReceipt({
  pid,
  result,
  onAnother,
}: {
  pid: string;
  result: TradeResult;
  onAnother: () => void;
}) {
  return (
    <section className="manual-result" aria-live="polite">
      <span className="manual-result-mark">✓</span>
      <span className="microlabel">Ledger mutation recorded</span>
      <h3>{result.side === "buy" ? "Manual Buy complete" : "Manual Sell complete"}</h3>
      <p>{result.message}</p>
      <dl>
        <div><dt>Transaction ID</dt><dd><code>{result.transaction_id}</code></dd></div>
        <div><dt>Filled</dt><dd>{result.shares.toLocaleString()} {result.ticker} @ {usd(result.price, { cents: true })}</dd></div>
        <div><dt>Notional</dt><dd>{usd(result.total_value, { cents: true })}</dd></div>
        {result.side === "sell" && result.price_source === "operator" ? (
          <div><dt>Price source</dt><dd>Entered by you, no live quote</dd></div>
        ) : null}
        {result.side === "buy" ? (
          <>
            <div><dt>Fixed stop</dt><dd>{usd(result.stop_loss, { cents: true })}</dd></div>
            <div><dt>Target</dt><dd>{usd(result.take_profit, { cents: true })}</dd></div>
            <div><dt>Cash after</dt><dd>{usd(result.remaining_cash, { cents: true })}</dd></div>
          </>
        ) : (
          <div><dt>Shares remaining</dt><dd>{result.remaining_shares.toLocaleString()}</dd></div>
        )}
      </dl>
      <div className="manual-result-actions">
        <a href={to.position(pid, result.ticker)}>Inspect {result.ticker}</a>
        <button type="button" onClick={onAnother}>
          Start another manual trade
        </button>
      </div>
    </section>
  );
}

export function OwnerPriceReview({
  ticker,
  shares,
  price,
  total,
}: {
  ticker: string;
  shares: number;
  price: number;
  total: number;
}) {
  return (
    <p className="manual-owner-price-review">
      There is no live quote for {ticker}. Sell {shares.toLocaleString()} {ticker} at{" "}
      {usd(price, { cents: true })} a share, the price you entered, for total proceeds of{" "}
      {usd(total, { cents: true })}. This action writes immediately to the portfolio ledger and is
      not part of PM proposal execution.
    </p>
  );
}

export default function ManualTradeFlow({
  pid,
  portfolioName,
  initialSide,
  initialTicker,
}: {
  pid: string;
  portfolioName: string;
  initialSide: ManualTradeSide;
  initialTicker: string | null;
}) {
  const queryClient = useQueryClient();
  const state = useDeskState(pid);
  const [side, setSide] = useState<ManualTradeSide>(initialSide);
  const [tickerInput, setTickerInput] = useState((initialTicker ?? "").toUpperCase());
  const [quoteTicker, setQuoteTicker] = useState((initialTicker ?? "").toUpperCase() || null);
  const [shares, setShares] = useState("");
  const [stopPct, setStopPct] = useState("");
  const [targetPct, setTargetPct] = useState("");
  const [enteredPrice, setEnteredPrice] = useState("");
  const [step, setStep] = useState<"input" | "review" | "result">("input");
  const [result, setResult] = useState<TradeResult | null>(null);

  const quote = useCandidateQuote(pid, quoteTicker);
  const quoteTimestamp = quote.data?.quoted_at ||
    (quote.dataUpdatedAt ? new Date(quote.dataUpdatedAt).toISOString() : undefined);
  const positions = state.data?.positions ?? [];
  const position = positions.find(
    (row) => row.ticker.toUpperCase() === (quoteTicker ?? "").toUpperCase(),
  );

  // A held name with no live quote (delisted, bought out) can be closed at a price
  // the owner enters. Buy never gets this: it still needs a live quote.
  const noQuoteSell =
    side === "sell" && !quote.isFetching && quote.isError && isNoQuoteError(quote.error) && !!position;
  const priceValue = enteredPrice || lastKnownPrice(position);
  const ownerPrice = noQuoteSell ? parseEnteredPrice(priceValue) : null;
  const staleRefreshes = failedRefreshes(state.data?.stale_alerts, quoteTicker ?? "");

  const defaultShares = quote.data
    ? String(
        side === "buy"
          ? Math.max(1, quote.data.suggested_shares)
          : position?.shares ?? 0,
      )
    : noQuoteSell
      ? String(position?.shares ?? 0)
      : "";
  const sharesValue = shares || defaultShares;
  const stopValue = stopPct || (quote.data ? String(quote.data.default_stop_loss_pct) : "");
  const targetValue =
    targetPct || (quote.data ? String(quote.data.default_take_profit_pct) : "");
  const integerShares = Math.floor(Number(sharesValue) || 0);
  const unitPrice = quote.data ? quote.data.price : ownerPrice ?? 0;
  const notional = integerShares * unitPrice;
  const cashNow = quote.data?.available_cash ?? state.data?.cash ?? 0;
  const currentShares = position?.shares ?? 0;
  const resultingShares =
    side === "buy" ? currentShares + integerShares : Math.max(0, currentShares - integerShares);
  const resultingCash = quote.data || noQuoteSell
    ? side === "buy"
      ? cashNow - notional
      : cashNow + notional
    : 0;
  const validBuy =
    side === "buy" &&
    !!quote.data &&
    integerShares > 0 &&
    notional <= quote.data.available_cash &&
    Number(stopValue) > 0 &&
    Number(targetValue) > 0;
  const validSell =
    side === "sell" &&
    (!!quote.data || (noQuoteSell && ownerPrice !== null)) &&
    !!position &&
    integerShares > 0 &&
    integerShares <= position.shares;
  const valid = validBuy || validSell;

  const mutation = useMutation({
    mutationFn: async () => {
      if (!valid) throw new Error("Trade details are not valid.");
      if (side === "sell" && !quote.data) {
        if (!position || ownerPrice === null) throw new Error("Trade details are not valid.");
        const response = await crApi.sell(
          pid,
          position.ticker,
          integerShares === position.shares ? undefined : integerShares,
          ownerPrice,
        );
        return { side: "sell" as const, ...response };
      }
      if (!quote.data) throw new Error("Trade details are not valid.");
      if (side === "buy") {
        const response = await crApi.buy(pid, {
          ticker: quote.data.ticker,
          shares: integerShares,
          stop_loss_pct: Number(stopValue),
          take_profit_pct: Number(targetValue),
        });
        return { side: "buy" as const, ...response };
      }
      const response = await crApi.sell(
        pid,
        quote.data.ticker,
        integerShares === position?.shares ? undefined : integerShares,
      );
      return { side: "sell" as const, ...response };
    },
    onError: () => {
      // A refused owner price (a live quote has appeared) is fixed by re-asking for the quote.
      if (noQuoteSell) void queryClient.invalidateQueries({ queryKey: ["cr", "candidate-quote", pid, quoteTicker] });
    },
    onSuccess: async (response) => {
      setResult(response);
      setStep("result");
      await refreshAfterTrade(queryClient, pid, response.ticker);
    },
  });

  const setTradeSide = (next: ManualTradeSide) => {
    setSide(next);
    setStep("input");
    setResult(null);
    setShares("");
    setEnteredPrice("");
    setStopPct("");
    setTargetPct("");
    setQuoteTicker(null);
    setTickerInput("");
  };

  const requestQuote = () => {
    const ticker = tickerInput.trim().toUpperCase();
    if (!ticker) return;
    setQuoteTicker(ticker);
    setShares("");
    setEnteredPrice("");
    setStep("input");
    setResult(null);
  };

  const selectHeldTicker = (ticker: string) => {
    setTickerInput(ticker);
    setQuoteTicker(ticker);
    setShares("");
    setEnteredPrice("");
    setStep("input");
  };

  const heldOptions = [...positions].sort((a, b) => a.ticker.localeCompare(b.ticker));

  return (
    <ContextDrawer
      eyebrow="Protected operator workflow"
      title={side === "buy" ? "Manual Buy" : "Manual Sell"}
      meta={portfolioName}
      backHref={to.commands(pid)}
      wide
      className="manual-trade-drawer"
    >
      <div className="manual-origin">
        <span className="led warn" aria-hidden="true" />
        <div>
          <b>Operator-initiated; not generated by the current PM proposal batch.</b>
          <p>
            This path writes directly to the portfolio ledger only after a fresh quote, review, and
            explicit confirmation.
          </p>
        </div>
      </div>

      <div className="manual-side-tabs" role="tablist" aria-label="Manual trade side">
        <button
          type="button"
          role="tab"
          aria-selected={side === "buy"}
          className={side === "buy" ? "on buy" : ""}
          onClick={() => setTradeSide("buy")}
        >
          Manual Buy
        </button>
        <button
          type="button"
          role="tab"
          aria-selected={side === "sell"}
          className={side === "sell" ? "on sell" : ""}
          onClick={() => setTradeSide("sell")}
        >
          Manual Sell
        </button>
      </div>

      <div className="manual-steps" aria-label="Trade workflow progress">
        <span className={step === "input" ? "on" : "done"}><b>1</b> Input</span>
        <i />
        <span className={step === "review" ? "on" : step === "result" ? "done" : ""}><b>2</b> Review</span>
        <i />
        <span className={step === "result" ? "on" : ""}><b>3</b> Receipt</span>
      </div>

      {step === "result" && result ? (
        <ManualTradeReceipt
          pid={pid}
          result={result}
          onAnother={() => {
            setStep("input");
            setResult(null);
            setShares("");
            setEnteredPrice("");
            setQuoteTicker(null);
            setTickerInput("");
          }}
        />
      ) : (
        <>
          <section className="manual-ticket">
            <div className="manual-field ticker">
              <label htmlFor="manual-ticker">
                {side === "sell" ? "Held position" : "Ticker"}
              </label>
              {side === "sell" ? (
                <select
                  id="manual-ticker"
                  value={tickerInput}
                  onChange={(event) => selectHeldTicker(event.target.value)}
                >
                  <option value="">Select a held position</option>
                  {heldOptions.map((row) => (
                    <option key={row.ticker} value={row.ticker}>
                      {row.ticker} · {row.shares.toLocaleString()} shares
                    </option>
                  ))}
                </select>
              ) : (
                <div className="manual-inline-input">
                  <input
                    id="manual-ticker"
                    value={tickerInput}
                    onChange={(event) => setTickerInput(event.target.value.toUpperCase())}
                    onKeyDown={(event) => {
                      if (event.key === "Enter") requestQuote();
                    }}
                    placeholder="Ticker"
                    autoComplete="off"
                  />
                  <button type="button" onClick={requestQuote} disabled={!tickerInput.trim()}>
                    Fetch quote
                  </button>
                </div>
              )}
            </div>

            {quote.isFetching ? (
              <div className="manual-quote loading"><span className="led warn" /> Fetching current quote…</div>
            ) : noQuoteSell && position ? (
              <div className="manual-quote noquote">
                <div>
                  <b>No live quote for {position.ticker}</b>
                  <p>
                    There’s no live quote for {position.ticker}. If it’s been delisted or bought out,
                    enter the price per share you received, or the last price, to close it.
                  </p>
                  <p>
                    Last price on the books: {usd(position.current_price, { cents: true })}
                    {staleRefreshes >= 2 ? `, unpriced for ${staleRefreshes} refreshes in a row` : ""}.
                  </p>
                </div>
                <div className="manual-field">
                  <label htmlFor="manual-owner-price">Price per share</label>
                  <input
                    id="manual-owner-price"
                    type="number"
                    min={0.01}
                    step={0.01}
                    inputMode="decimal"
                    value={priceValue}
                    onChange={(event) => setEnteredPrice(event.target.value)}
                  />
                  <small>
                    {ownerPrice === null
                      ? "Enter a price of at least $0.01."
                      : enteredPrice
                        ? "Entered by you, not a market price."
                        : "Starts at the last price. Change it to what you received."}
                  </small>
                </div>
              </div>
            ) : quote.isError ? (
              <div className="manual-quote failure" role="alert">
                <span className="led fault" />
                <div><b>Quote unavailable — confirmation is blocked.</b><p>{quote.error instanceof Error ? quote.error.message : String(quote.error)}</p></div>
                <button type="button" onClick={() => quote.refetch()}>Retry</button>
              </div>
            ) : quote.data ? (
              <div className="manual-quote">
                <div>
                  <span className="microlabel">Current fetched quote</span>
                  <b>{quote.data.ticker}</b>
                  <p>{quote.data.name}{quote.data.sector ? ` · ${quote.data.sector}` : ""}</p>
                </div>
                <strong>{usd(quote.data.price, { cents: true })}</strong>
                <small>
                  {quoteAge(quoteTimestamp)}
                  {quoteTimestamp ? ` · ${new Date(quoteTimestamp).toLocaleTimeString()}` : ""}
                </small>
              </div>
            ) : (
              <div className="manual-quote empty">
                A current quote is required before this ticket can advance.
              </div>
            )}

            {quote.data || noQuoteSell ? (
              <>
                <div className="manual-field-grid">
                  <div className="manual-field">
                    <label htmlFor="manual-shares">Shares</label>
                    <input
                      id="manual-shares"
                      type="number"
                      min={1}
                      max={side === "sell" ? position?.shares : undefined}
                      step={1}
                      value={sharesValue}
                      onChange={(event) => setShares(event.target.value)}
                    />
                    <small>
                      {side === "buy" && quote.data
                        ? `Risk-sized suggestion: ${quote.data.suggested_shares.toLocaleString()}`
                        : position
                          ? `${position.shares.toLocaleString()} held`
                          : "Ticker is not held"}
                    </small>
                  </div>
                  <div className="manual-field">
                    <label>Estimated notional</label>
                    <output>{usd(notional, { cents: true })}</output>
                    <small>
                      {noQuoteSell
                        ? "Final fill uses the price you entered."
                        : "Final fill uses the endpoint’s fetched market price."}
                    </small>
                  </div>
                </div>

                {side === "buy" && quote.data ? (
                  <div className="manual-field-grid">
                    <div className="manual-field">
                      <label htmlFor="manual-stop">Stop loss %</label>
                      <input id="manual-stop" type="number" min={0.1} step={0.1} value={stopValue} onChange={(event) => setStopPct(event.target.value)} />
                      <small>{Number(stopValue) > 0 ? `≈ ${usd(quote.data.price * (1 - Number(stopValue) / 100), { cents: true })}` : "Required"}</small>
                    </div>
                    <div className="manual-field">
                      <label htmlFor="manual-target">Take profit %</label>
                      <input id="manual-target" type="number" min={0.1} step={0.1} value={targetValue} onChange={(event) => setTargetPct(event.target.value)} />
                      <small>{Number(targetValue) > 0 ? `≈ ${usd(quote.data.price * (1 + Number(targetValue) / 100), { cents: true })}` : "Required"}</small>
                    </div>
                  </div>
                ) : null}
              </>
            ) : null}
          </section>

          {quote.data || noQuoteSell ? (
            <section className="manual-impact">
              <span className="microlabel">Portfolio impact estimate</span>
              <dl>
                <div><dt>Cash now</dt><dd>{usd(cashNow, { cents: true })}</dd></div>
                <div><dt>{side === "buy" ? "Cost" : "Proceeds"}</dt><dd className={side === "buy" ? "neg" : "pos"}>{side === "buy" ? "−" : "+"}{usd(notional, { cents: true })}</dd></div>
                <div><dt>Estimated cash after</dt><dd>{usd(resultingCash, { cents: true })}</dd></div>
                <div><dt>Resulting position</dt><dd>{resultingShares.toLocaleString()} shares</dd></div>
              </dl>
              {!valid && integerShares > 0 ? (
                <p className="manual-validation" role="alert">
                  {side === "buy" && quote.data && notional > quote.data.available_cash
                    ? `Insufficient cash: this estimate exceeds available cash by ${usd(notional - quote.data.available_cash, { cents: true })}.`
                    : side === "sell" && !position
                      ? `${quote.data?.ticker ?? quoteTicker} is not held in this portfolio.`
                      : side === "sell" && position && integerShares > position.shares
                        ? `Cannot sell ${integerShares.toLocaleString()} shares; only ${position.shares.toLocaleString()} are held.`
                        : noQuoteSell
                          ? "Enter a positive whole-share quantity and a price of at least $0.01."
                          : "Enter a positive whole-share quantity and valid risk percentages."}
                </p>
              ) : null}
            </section>
          ) : null}

          {step === "review" && (quote.data || noQuoteSell) && valid ? (
            <section className="manual-confirmation">
              <span className="microlabel">Final review</span>
              <h3>
                Confirm Manual {side === "buy" ? "Buy" : "Sell"}
              </h3>
              {ownerPrice !== null && !quote.data && position ? (
                <OwnerPriceReview
                  ticker={position.ticker}
                  shares={integerShares}
                  price={ownerPrice}
                  total={notional}
                />
              ) : quote.data ? (
                <p>
                  Submit {integerShares.toLocaleString()} {quote.data.ticker} at the endpoint’s current
                  fetched market price. This action writes immediately to the portfolio ledger and is
                  not part of PM proposal execution.
                </p>
              ) : null}
              <div className="manual-confirm-line">
                <button type="button" onClick={() => setStep("input")}>Back to ticket</button>
                <button
                  type="button"
                  className={side === "sell" ? "danger" : "confirm"}
                  disabled={mutation.isPending}
                  onClick={() => mutation.mutate()}
                >
                  {mutation.isPending
                    ? "Submitting…"
                    : `Confirm Manual ${side === "buy" ? "Buy" : "Sell"}`}
                </button>
              </div>
              {mutation.isError ? (
                <div className="command-inline-error" role="alert">
                  {mutation.error instanceof Error ? mutation.error.message : String(mutation.error)}
                </div>
              ) : null}
            </section>
          ) : (
            <div className="manual-advance">
              <span>Review is required before the ledger can change.</span>
              <button
                type="button"
                disabled={!valid || quote.isFetching}
                onClick={() => setStep("review")}
              >
                Review Manual {side === "buy" ? "Buy" : "Sell"} →
              </button>
            </div>
          )}
        </>
      )}
    </ContextDrawer>
  );
}
