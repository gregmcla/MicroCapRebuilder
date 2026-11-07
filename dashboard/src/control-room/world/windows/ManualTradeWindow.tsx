// Manual Trade: fresh quote, review, explicit confirm, receipt. Same checks and calls as Classic's flow.
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { crApi } from "../../lib/api";
import { usd } from "../../lib/format";
import { useCandidateQuote, useDeskState } from "../../lib/hooks";
import { to, type ManualTradeSide } from "../../router";

type TradeResult =
  | { side: "buy"; transaction_id: string; ticker: string; shares: number; price: number; total_value: number; stop_loss: number; take_profit: number; remaining_cash: number; message: string }
  | { side: "sell"; transaction_id: string; ticker: string; shares: number; price: number; total_value: number; remaining_shares: number; partial: boolean; message: string };

const money = (n: number) => usd(n, { cents: true });

function quoteAge(value: string | undefined): string {
  if (!value) return "Freshness Unavailable";
  const t = new Date(value);
  if (Number.isNaN(t.getTime())) return value;
  const s = Math.max(0, Math.floor((Date.now() - t.getTime()) / 1000));
  const age = s < 60 ? `${s} Sec Old` : `${Math.floor(s / 60)} Min Old`;
  return `${age}, ${t.toLocaleTimeString("en-US", { hour: "numeric", minute: "2-digit" })}`;
}

export default function ManualTradeWindow({ pid, name, initialSide, initialTicker, onBack }: { pid: string; name: string; initialSide: ManualTradeSide; initialTicker: string | null; onBack(): void }) {
  const qc = useQueryClient();
  const state = useDeskState(pid);
  const [side, setSide] = useState<ManualTradeSide>(initialSide);
  const [tickerInput, setTickerInput] = useState((initialTicker ?? "").toUpperCase());
  const [quoteTicker, setQuoteTicker] = useState((initialTicker ?? "").toUpperCase() || null);
  const [shares, setShares] = useState("");
  const [stopPct, setStopPct] = useState("");
  const [targetPct, setTargetPct] = useState("");
  const [step, setStep] = useState<"input" | "review" | "result">("input");
  const [result, setResult] = useState<TradeResult | null>(null);

  const quote = useCandidateQuote(pid, quoteTicker);
  const quoteAt = quote.data?.quoted_at || (quote.dataUpdatedAt ? new Date(quote.dataUpdatedAt).toISOString() : undefined);
  const positions = state.data?.positions ?? [];
  const position = positions.find((p) => p.ticker.toUpperCase() === (quoteTicker ?? "").toUpperCase());
  const defaultShares = quote.data ? String(side === "buy" ? Math.max(1, quote.data.suggested_shares) : position?.shares ?? 0) : "";
  const sharesValue = shares || defaultShares;
  const stopValue = stopPct || (quote.data ? String(quote.data.default_stop_loss_pct) : "");
  const targetValue = targetPct || (quote.data ? String(quote.data.default_take_profit_pct) : "");
  const whole = Math.floor(Number(sharesValue) || 0);
  const notional = quote.data ? whole * quote.data.price : 0;
  const held = position?.shares ?? 0;
  const afterShares = side === "buy" ? held + whole : Math.max(0, held - whole);
  const afterCash = quote.data ? (side === "buy" ? quote.data.available_cash - notional : quote.data.available_cash + notional) : 0;
  const validBuy = side === "buy" && !!quote.data && whole > 0 && notional <= quote.data.available_cash && Number(stopValue) > 0 && Number(targetValue) > 0;
  const validSell = side === "sell" && !!quote.data && !!position && whole > 0 && whole <= position.shares;
  const valid = validBuy || validSell;

  const trade = useMutation({
    mutationFn: async () => {
      if (!quote.data || !valid) throw new Error("Trade details are not valid.");
      if (side === "buy") {
        const r = await crApi.buy(pid, { ticker: quote.data.ticker, shares: whole, stop_loss_pct: Number(stopValue), take_profit_pct: Number(targetValue) });
        return { side: "buy" as const, ...r };
      }
      const r = await crApi.sell(pid, quote.data.ticker, whole === position?.shares ? undefined : whole);
      return { side: "sell" as const, ...r };
    },
    onSuccess: async (r) => {
      setResult(r);
      setStep("result");
      await Promise.all(
        [["state", pid], ["overview"], ["status-vector"], ["risk", pid], ["warnings", pid], ["lineage", pid, r.ticker], ["lineage-summary", pid, r.ticker], ["trade-reviews", pid], ["operations"]].map((k) =>
          qc.invalidateQueries({ queryKey: ["cr", ...k] }),
        ),
      );
    },
  });

  const clearTicket = () => {
    setStep("input");
    setResult(null);
    setShares("");
    setQuoteTicker(null);
    setTickerInput("");
  };
  const pickSide = (next: ManualTradeSide) => {
    setSide(next);
    clearTicket();
    setStopPct("");
    setTargetPct("");
  };
  const requestQuote = () => {
    const t = tickerInput.trim().toUpperCase();
    if (!t) return;
    setQuoteTicker(t);
    setShares("");
    setStep("input");
    setResult(null);
  };
  const sideName = side === "buy" ? "Buy" : "Sell";
  const problem =
    !valid && whole > 0 && quote.data
      ? side === "buy" && notional > quote.data.available_cash
        ? `Not enough cash: this is ${money(notional - quote.data.available_cash)} more than the desk has.`
        : side === "sell" && !position
          ? `${quote.data.ticker} is not held on this desk.`
          : side === "sell" && position && whole > position.shares
            ? `Can’t sell ${whole.toLocaleString("en-US")} shares. Only ${position.shares.toLocaleString("en-US")} are held.`
            : "Enter a whole number of shares and valid stop and target percentages."
      : null;

  return (
    <div className="lm-win narrow" role="dialog" aria-label={`Manual trade on ${name}`}>
      <header>
        <div>
          <h2>Manual {sideName}</h2>
          <p className="lm-lead" style={{ margin: "2px 0 0" }}>{name}. You’re starting this trade, not the PM.</p>
        </div>
        <button type="button" className="lm-btn sm" onClick={onBack}>Close</button>
      </header>
      {step === "result" && result ? (
        <>
          <div className="pscroll" aria-live="polite">
            <p className="lm-saved"><b>Manual {result.side === "buy" ? "Buy" : "Sell"} Recorded</b> {result.message}</p>
            <div className="lm-ro"><span>Filled</span><b>{result.shares.toLocaleString("en-US")} {result.ticker} At {money(result.price)}</b></div>
            <div className="lm-ro"><span>Total</span><b>{money(result.total_value)}</b></div>
            {result.side === "buy" ? (
              <>
                <div className="lm-ro"><span>Stop</span><b>{money(result.stop_loss)}</b></div>
                <div className="lm-ro"><span>Target</span><b>{money(result.take_profit)}</b></div>
                <div className="lm-ro"><span>Cash After</span><b>{money(result.remaining_cash)}</b></div>
              </>
            ) : (
              <div className="lm-ro"><span>Shares Remaining</span><b>{result.remaining_shares.toLocaleString("en-US")}</b></div>
            )}
            <div className="lm-ro"><span>Transaction</span><b>{result.transaction_id}</b></div>
          </div>
          <div className="lm-foot">
            <a className="lm-btn" href={to.position(pid, result.ticker)} style={{ textDecoration: "none" }}>Open {result.ticker}</a>
            <button type="button" className="lm-btn pri" onClick={clearTicket}>Start Another Trade</button>
          </div>
        </>
      ) : (
        <>
          <div className="psub">
            <div className="lm-seg">
              <button type="button" aria-current={side === "buy"} onClick={() => pickSide("buy")}>Buy</button>
              <button type="button" aria-current={side === "sell"} onClick={() => pickSide("sell")}>Sell</button>
            </div>
          </div>
          <div className="pscroll">
            <label className="lm-fld">
              <span>{side === "sell" ? "Held Position" : "Ticker"}</span>
              {side === "sell" ? (
                <select
                  className="lm-input"
                  value={tickerInput}
                  onChange={(e) => {
                    setTickerInput(e.target.value);
                    setQuoteTicker(e.target.value);
                    setShares("");
                    setStep("input");
                  }}
                >
                  <option value="">Select A Held Position</option>
                  {[...positions].sort((a, b) => a.ticker.localeCompare(b.ticker)).map((p) => (
                    <option key={p.ticker} value={p.ticker}>
                      {p.ticker}, {p.shares.toLocaleString("en-US")} Shares
                    </option>
                  ))}
                </select>
              ) : (
                <span className="lm-inline">
                  <input className="lm-input" value={tickerInput} onChange={(e) => setTickerInput(e.target.value.toUpperCase())} onKeyDown={(e) => e.key === "Enter" && requestQuote()} placeholder="Ticker" autoComplete="off" />
                  <button type="button" className="lm-btn sm" onClick={requestQuote} disabled={!tickerInput.trim()}>Get Quote</button>
                </span>
              )}
            </label>
            {quote.isFetching ? (
              <p className="lm-empty">Fetching the current quote…</p>
            ) : quote.isError ? (
              <p className="lm-warn" role="alert">
                <b>Quote Unavailable, So This Trade Can’t Continue</b> {(quote.error as Error).message}{" "}
                <button type="button" className="lm-lnk" onClick={() => quote.refetch()}>Retry</button>
              </p>
            ) : quote.data ? (
              <div className="lm-quoteb">
                <div>
                  <b>{quote.data.ticker}</b>
                  <span>{quote.data.name}{quote.data.sector ? `, ${quote.data.sector}` : ""}</span>
                </div>
                <div className="r">
                  <b>{money(quote.data.price)}</b>
                  <span>{quoteAge(quoteAt)}</span>
                </div>
              </div>
            ) : (
              <p className="lm-empty">{side === "sell" ? "Pick a holding to get its current quote." : "A current quote is needed before this trade can continue."}</p>
            )}
            {quote.data ? (
              <>
                <div className="lm-two">
                  <label className="lm-fld">
                    <span>Shares</span>
                    <input className="lm-input" type="number" min={1} max={side === "sell" ? position?.shares : undefined} step={1} value={sharesValue} onChange={(e) => setShares(e.target.value)} />
                    <small>{side === "buy" ? `Suggested Size: ${quote.data.suggested_shares.toLocaleString("en-US")}` : position ? `${position.shares.toLocaleString("en-US")} Held` : "Not Held"}</small>
                  </label>
                  <div className="lm-fld">
                    <span>Estimated Total</span>
                    <b className="lm-out">{money(notional)}</b>
                    <small>The fill uses the market price when you confirm.</small>
                  </div>
                </div>
                {side === "buy" ? (
                  <div className="lm-two">
                    <label className="lm-fld">
                      <span>Stop Loss %</span>
                      <input className="lm-input" type="number" min={0.1} step={0.1} value={stopValue} onChange={(e) => setStopPct(e.target.value)} />
                      <small>{Number(stopValue) > 0 ? `About ${money(quote.data.price * (1 - Number(stopValue) / 100))}` : "Required"}</small>
                    </label>
                    <label className="lm-fld">
                      <span>Take Profit %</span>
                      <input className="lm-input" type="number" min={0.1} step={0.1} value={targetValue} onChange={(e) => setTargetPct(e.target.value)} />
                      <small>{Number(targetValue) > 0 ? `About ${money(quote.data.price * (1 + Number(targetValue) / 100))}` : "Required"}</small>
                    </label>
                  </div>
                ) : null}
                <h3>What This Does</h3>
                <div className="lm-ro"><span>Cash Now</span><b>{money(quote.data.available_cash)}</b></div>
                <div className="lm-ro"><span>{side === "buy" ? "Cost" : "Proceeds"}</span><b className={side === "buy" ? "neg" : "pos"}>{side === "buy" ? "−" : "+"}{money(notional)}</b></div>
                <div className="lm-ro"><span>Estimated Cash After</span><b>{money(afterCash)}</b></div>
                <div className="lm-ro"><span>Shares After</span><b>{afterShares.toLocaleString("en-US")}</b></div>
                {problem ? <p className="lm-warn" role="alert">{problem}</p> : null}
              </>
            ) : null}
            {step === "review" && quote.data && valid ? (
              <section className="lm-group">
                <h3>Confirm Manual {sideName}</h3>
                <p className="lm-lead">
                  {sideName} {whole.toLocaleString("en-US")} {quote.data.ticker} at the current market price. This writes to the desk’s ledger right away and isn’t part of a PM batch.
                </p>
                {trade.isError ? <p className="lm-warn" role="alert"><b>The Trade Was Not Recorded</b> {(trade.error as Error).message}</p> : null}
              </section>
            ) : null}
          </div>
          <div className="lm-foot">
            {step === "review" && quote.data && valid ? (
              <>
                <button type="button" className="lm-btn" onClick={() => setStep("input")}>Back</button>
                <button type="button" className={`lm-btn ${side === "sell" ? "dan" : "pri"}`} disabled={trade.isPending} onClick={() => trade.mutate()}>
                  {trade.isPending ? "Submitting…" : `Confirm Manual ${sideName}`}
                </button>
              </>
            ) : (
              <>
                <span>Nothing changes until you review and confirm.</span>
                <button type="button" className="lm-btn pri" disabled={!valid || quote.isFetching} onClick={() => setStep("review")}>Review Manual {sideName}</button>
              </>
            )}
          </div>
        </>
      )}
    </div>
  );
}
