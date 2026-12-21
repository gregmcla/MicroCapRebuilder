import { useMemo, useState } from "react";
import type { ClosedTrade } from "../../lib/types";
import { pct, sgn, usd } from "../lib/format";
import {
  useDecisionTrace,
  useDecisionsRecent,
  useTradeReviews,
} from "../lib/hooks";
import { decisionCounts, summaryEntries } from "../lib/decisionCounts";
import { to } from "../router";
import {
  filterTraces,
  filterTrades,
  labelize,
  traceTimestamp,
  type RecordKind,
  type RecordOutcome,
  type RecordWindow,
} from "./derive";

function tradeDateMs(trade: ClosedTrade): number {
  return new Date(`${trade.exit_date}T12:00:00Z`).getTime();
}

export default function RecordView({
  pid,
  ticker,
  traceId,
}: {
  pid: string;
  ticker?: string | null;
  traceId?: string | null;
}) {
  const reviews = useTradeReviews(pid);
  const decisions = useDecisionsRecent(pid);
  const trace = useDecisionTrace(pid, traceId ?? null);
  const [kind, setKind] = useState<RecordKind>("all");
  const [tickerFilter, setTickerFilter] = useState(ticker ?? "");
  const [outcome, setOutcome] = useState<RecordOutcome>("all");
  const [window, setWindow] = useState<RecordWindow>("90D");
  const [action, setAction] = useState<"ALL" | "BUY" | "SELL">("ALL");

  const referenceMs = useMemo(() => {
    const timestamps = [
      ...(reviews.data?.trades ?? []).map(tradeDateMs),
      ...(decisions.data ?? []).map((item) => new Date(traceTimestamp(item)).getTime()),
    ].filter(Number.isFinite);
    return timestamps.length ? Math.max(...timestamps) : 0;
  }, [decisions.data, reviews.data?.trades]);

  const trades = useMemo(
    () =>
      filterTrades(
        reviews.data?.trades ?? [],
        tickerFilter,
        outcome,
        window,
        referenceMs,
      ).sort((a, b) => tradeDateMs(b) - tradeDateMs(a)),
    [outcome, referenceMs, reviews.data?.trades, tickerFilter, window],
  );
  const traces = useMemo(
    () =>
      filterTraces(
        decisions.data ?? [],
        tickerFilter,
        outcome,
        window,
        referenceMs,
      ).sort(
        (a, b) =>
          new Date(traceTimestamp(b)).getTime() -
          new Date(traceTimestamp(a)).getTime(),
      ),
    [decisions.data, outcome, referenceMs, tickerFilter, window],
  );
  const transactions = (trace.data?.execute_step?.transactions_written ?? []).filter(
    (transaction) => action === "ALL" || transaction.action.toUpperCase() === action,
  );

  return (
    <div className="intel-view record-view">
      <section className="record-controls" aria-label="Record filters">
        <div className="record-kind">
          {(["all", "trades", "decisions"] as RecordKind[]).map((value) => (
            <button key={value} type="button" className={kind === value ? "on" : ""} onClick={() => setKind(value)}>
              {value}
            </button>
          ))}
        </div>
        <label>
          <span>Ticker</span>
          <input value={tickerFilter} onChange={(event) => setTickerFilter(event.target.value.toUpperCase())} placeholder="ALL" />
        </label>
        <label>
          <span>Date</span>
          <select value={window} onChange={(event) => setWindow(event.target.value as RecordWindow)}>
            <option value="30D">30D</option>
            <option value="90D">90D</option>
            <option value="ALL">All</option>
          </select>
        </label>
        <label>
          <span>Outcome</span>
          <select value={outcome} onChange={(event) => setOutcome(event.target.value as RecordOutcome)}>
            <option value="all">All</option>
            <option value="gain">Gain</option>
            <option value="loss">Loss</option>
            <option value="approved">Approved</option>
            <option value="modified">Trimmed</option>
            <option value="vetoed">Rejected</option>
          </select>
        </label>
        <span className="record-reference">
          {referenceMs
            ? `Windows end at latest record · ${new Date(referenceMs).toISOString().slice(0, 10)}`
            : reviews.isLoading || decisions.isLoading
              ? "Reading the record…"
              : "No record date available"}
        </span>
      </section>

      {traceId ? (
        <section className="intel-panel trace-detail">
          <header>
            <span className="microlabel">Decision trace</span>
            <a href={to.intelligence(pid, "record", { ticker: tickerFilter || null })}>Close trace ×</a>
          </header>
          {trace.isError ? (
            <div className="intel-inline-error">
              Trace {traceId} unavailable · <button type="button" onClick={() => trace.refetch()}>retry</button>
            </div>
          ) : trace.isLoading || !trace.data ? (
            <div className="intel-inline-loading">Reading proposal-level trace…</div>
          ) : (
            <>
              <div className="trace-title">
                <div>
                  <b>{trace.data.trace_id}</b>
                  <span>{trace.data.started_at?.replace("T", " ").slice(0, 19) ?? "start time unavailable"} · {trace.data.branch ?? "branch unavailable"} · {trace.data.analyze_mode ?? "mode unavailable"}</span>
                </div>
                <div>
                  {summaryEntries(trace.data.final_summary).map(([label, value]) => (
                    <span key={label}><small>{label}</small><b>{value}</b></span>
                  ))}
                </div>
              </div>
              <div className="trace-steps">
                {(trace.data.steps ?? []).map((step, index) => (
                  <article key={`${step.step_name ?? step.name ?? "step"}:${index}`}>
                    <span>{String(index + 1).padStart(2, "0")}</span>
                    <i className={step.error ? "error" : ""} />
                    <div>
                      <b>{labelize(step.step_name ?? step.name ?? "Unnamed step")}</b>
                      <small>{step.duration_ms == null ? "duration unavailable" : `${Math.round(step.duration_ms)} ms`}</small>
                      {step.error ? <p>{String(step.error)}</p> : null}
                    </div>
                  </article>
                ))}
              </div>
              <div className="trace-execution">
                <div>
                  <span className="microlabel">Execution record</span>
                  <div className="action-filter">
                    {(["ALL", "BUY", "SELL"] as const).map((value) => (
                      <button key={value} type="button" className={action === value ? "on" : ""} onClick={() => setAction(value)}>{value}</button>
                    ))}
                  </div>
                </div>
                {trace.data.execute_step ? (
                  <>
                    <div className="execution-rows">
                      {transactions.map((transaction) => (
                        <a key={transaction.transaction_id ?? transaction.proposal_id} href={to.position(pid, transaction.ticker)}>
                          <b>{transaction.action}</b>
                          <strong>{transaction.ticker}</strong>
                          <span>{transaction.shares.toLocaleString()} @ {usd(transaction.price)}</span>
                          <small>{transaction.transaction_id ?? "transaction id unavailable"}</small>
                        </a>
                      ))}
                    </div>
                    {(trace.data.execute_step.drops ?? []).length ? (
                      <div className="trace-drops">{trace.data.execute_step.drops?.length} proposal(s) dropped during execution validation.</div>
                    ) : null}
                  </>
                ) : <div className="intel-empty">This analysis trace has no execution step attached.</div>}
              </div>
            </>
          )}
        </section>
      ) : null}

      <section className="record-grid">
        {kind !== "decisions" ? (
          <article className="intel-panel record-column">
            <header>
              <span className="microlabel">Completed trades</span>
              <span>{reviews.data ? `${trades.length} of ${reviews.data.trades.length}` : "—"}</span>
            </header>
            {reviews.isError ? (
              <div className="intel-inline-error">Trade-review source unavailable · <button type="button" onClick={() => reviews.refetch()}>retry</button></div>
            ) : reviews.isLoading ? (
              <div className="intel-inline-loading">Reading completed trades…</div>
            ) : trades.length ? (
              <div className="record-trades">
                {trades.map((trade) => (
                  <article key={trade.trade_id}>
                    <a href={to.position(pid, trade.ticker, "history")}>
                      <b>{trade.ticker}</b>
                      <span>{trade.exit_date}</span>
                      <strong className={trade.pnl_pct == null ? "" : sgn(trade.pnl_pct)}>
                        {trade.pnl_pct == null ? "P&L —" : pct(trade.pnl_pct)}
                      </strong>
                      <small>{trade.holding_days}d · {trade.exit_reason || "exit reason unavailable"}</small>
                    </a>
                    <details>
                      <summary>Post-mortem</summary>
                      <p>{trade.summary || "No post-mortem summary supplied."}</p>
                      <span><b>Worked:</b> {trade.what_worked || "Not supplied"}</span>
                      <span><b>Failed:</b> {trade.what_failed || "Not supplied"}</span>
                      <span><b>Recommendation:</b> {trade.recommendation || "Not supplied"}</span>
                    </details>
                  </article>
                ))}
              </div>
            ) : <div className="intel-empty">No completed trades match these filters.</div>}
          </article>
        ) : null}

        {kind !== "trades" ? (
          <article className="intel-panel record-column">
            <header>
              <span className="microlabel">Decision traces</span>
              <span>{decisions.data ? `${traces.length} of ${decisions.data.length}` : "—"}</span>
            </header>
            {decisions.isError ? (
              <div className="intel-inline-error">Decision source unavailable · <button type="button" onClick={() => decisions.refetch()}>retry</button></div>
            ) : decisions.isLoading ? (
              <div className="intel-inline-loading">Reading decision traces…</div>
            ) : traces.length ? (
              <div className="record-traces">
                {traces.map((item) => (
                  <a key={item.trace_id} href={to.intelligence(pid, "record", { ticker: tickerFilter || null, trace: item.trace_id })}>
                    <div>
                      <b>{item.trace_id}</b>
                      <span>{traceTimestamp(item).replace("T", " ").slice(0, 19)} · {item.branch ?? "branch unavailable"} · {item.mode ?? "mode unavailable"}</span>
                    </div>
                    <div>
                      <span><b>{decisionCounts(item).approved}</b> approved</span>
                      <span><b>{decisionCounts(item).modified ?? "—"}</b> {decisionCounts(item).modified == null ? "trimmed, not recorded" : "trimmed"}</span>
                      <span><b>{decisionCounts(item).vetoed ?? "—"}</b> {decisionCounts(item).vetoed == null ? "rejected, not recorded" : "rejected"}</span>
                    </div>
                    <small>{(item.tickers ?? []).slice(0, 8).join(" · ")}{(item.tickers?.length ?? 0) > 8 ? ` · +${(item.tickers?.length ?? 0) - 8}` : ""}</small>
                  </a>
                ))}
              </div>
            ) : <div className="intel-empty">No decision traces match these filters.</div>}
          </article>
        ) : null}
      </section>
    </div>
  );
}
