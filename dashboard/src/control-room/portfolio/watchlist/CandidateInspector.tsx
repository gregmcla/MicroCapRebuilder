import { useState } from "react";
import { pct, sgn, usd } from "../../lib/format";
import {
  useCandidateQuote,
  usePositionChart,
  useTickerInfo,
  useWatchlist,
} from "../../lib/hooks";
import { to } from "../../router";
import ContextDrawer from "../../shell/ContextDrawer";
import PositionPriceChart from "../position-inspector/PositionPriceChart";
import { candidateRank } from "./derive";

type CandidateSection = "candidate" | "chart" | "company" | "action";
const SECTIONS: CandidateSection[] = ["candidate", "chart", "company", "action"];
const RANGES = ["5D", "1M", "3M", "YTD", "ALL"];

function sourceError(error: unknown): string {
  return error instanceof Error ? error.message : "The source did not return usable data.";
}

function Fact({ label, value, tone }: { label: string; value: string; tone?: string }) {
  return (
    <div className={`inspector-fact${tone ? ` ${tone}` : ""}`}>
      <span>{label}</span>
      <b>{value}</b>
    </div>
  );
}

export default function CandidateInspector({ pid, ticker: tickerProp }: { pid: string; ticker: string }) {
  const ticker = tickerProp.toUpperCase();
  const [section, setSection] = useState<CandidateSection>("candidate");
  const [range, setRange] = useState("1M");
  const watchlist = useWatchlist(pid);
  const quote = useCandidateQuote(pid, ticker);
  const info = useTickerInfo(pid, ticker);
  const chart = usePositionChart(ticker, range);
  const candidates = watchlist.data?.candidates ?? [];
  const candidate = candidates.find((row) => row.ticker.toUpperCase() === ticker);
  const rank = candidateRank(candidates, ticker);
  const priceMove =
    quote.data && quote.data.prev_close && quote.data.prev_close > 0
      ? ((quote.data.price - quote.data.prev_close) / quote.data.prev_close) * 100
      : null;

  return (
    <ContextDrawer
      eyebrow="Candidate inspector"
      title={ticker}
      meta="Stage 4.4 · not a PM proposal"
      backHref={to.watchlist(pid)}
      className="position-inspector-drawer candidate-inspector-drawer"
    >
      <div className="position-inspector-mast candidate">
        <div>
          <span>{quote.data?.name || info.data?.name || "Reading candidate record…"}</span>
          <b>{quote.data ? usd(quote.data.price, { cents: true }) : "QUOTE —"}</b>
        </div>
        <span className={priceMove == null ? "muted" : sgn(priceMove)}>
          {priceMove == null ? "MOVE UNAVAILABLE" : `${pct(priceMove)} VS PREV CLOSE`}
        </span>
      </div>
      <nav className="position-inspector-tabs candidate" role="tablist" aria-label={`${ticker} candidate evidence`}>
        {SECTIONS.map((value) => (
          <button
            key={value}
            type="button"
            role="tab"
            aria-selected={section === value}
            className={section === value ? "on" : ""}
            onClick={() => setSection(value)}
          >
            {value}
          </button>
        ))}
      </nav>
      <section className="position-inspector-panel" role="tabpanel">
        {section === "candidate" ? (
          <>
            <header className="inspector-section-head">
              <span className="microlabel">Opportunity evidence</span>
              <p>Scored discovery evidence. This candidate is not a PM recommendation or proposal.</p>
            </header>
            {watchlist.isError ? (
              <div className="inspector-source failure">
                <span className="led fault" />
                <div><b>Watchlist source unavailable</b><p>{sourceError(watchlist.error)}</p></div>
              </div>
            ) : watchlist.isLoading ? (
              <div className="inspector-source loading"><span className="led warn" />Reading watchlist evidence…</div>
            ) : candidate ? (
              <>
                <div className="candidate-rankline">
                  <strong>#{rank ?? "—"}</strong>
                  <div>
                    <b>{(candidate.blended ?? candidate.score).toFixed(1)} blended score</b>
                    <span>{candidate.source || "Discovery source unavailable"}</span>
                  </div>
                </div>
                <div className="inspector-facts">
                  <Fact label="Raw score" value={candidate.score.toFixed(1)} />
                  <Fact
                    label="Score change"
                    value={candidate.score_delta == null ? "Unavailable" : `${candidate.score_delta > 0 ? "+" : ""}${candidate.score_delta.toFixed(1)} pts`}
                    tone={candidate.score_delta == null ? undefined : sgn(candidate.score_delta)}
                  />
                  <Fact label="Sector" value={candidate.sector || "Unavailable"} />
                  <Fact label="Added" value={candidate.added_date || "Unavailable"} />
                  <Fact label="Social heat" value={candidate.social_heat || "Not supplied"} />
                  <Fact label="Social rank" value={candidate.social_rank == null ? "Not supplied" : String(candidate.social_rank)} />
                </div>
                <div className="candidate-notes">
                  <span className="microlabel">Discovery rationale / notes</span>
                  <p>{candidate.notes || "No candidate notes were supplied by the current watchlist contract."}</p>
                </div>
              </>
            ) : (
              <div className="inspector-empty">
                {ticker} is not on the current board. It may have been removed since this deep link was created.
              </div>
            )}
            {quote.isError ? (
              <div className="inspector-source failure">
                <span className="led fault" />
                <div><b>Candidate quote unavailable</b><p>{sourceError(quote.error)}</p></div>
                <button type="button" onClick={() => quote.refetch()}>Retry</button>
              </div>
            ) : quote.isLoading ? (
              <div className="inspector-source loading"><span className="led warn" />Fetching current quote…</div>
            ) : quote.data ? (
              <>
                <div className="quote-integrity">
                  <span className="led ok" />
                  <b>Quote retrieved for inspection</b>
                  <span>
                    Received {new Date(quote.dataUpdatedAt).toLocaleTimeString(undefined, {
                      hour: "numeric",
                      minute: "2-digit",
                      second: "2-digit",
                    })}; the endpoint supplies no market timestamp.
                  </span>
                </div>
                <div className="inspector-facts">
                  <Fact label="Price" value={usd(quote.data.price, { cents: true })} />
                  <Fact label="Previous close" value={quote.data.prev_close == null ? "Unavailable" : usd(quote.data.prev_close, { cents: true })} />
                  <Fact label="Available cash" value={usd(quote.data.available_cash, { cents: true })} />
                  <Fact label="Suggested shares" value={quote.data.suggested_shares.toLocaleString()} />
                </div>
              </>
            ) : null}
          </>
        ) : null}

        {section === "chart" ? (
          <>
            <header className="inspector-section-head">
              <span className="microlabel">Market record</span>
              <p>Historical OHLC evidence for context. It does not imply a PM recommendation.</p>
            </header>
            <div className="position-chart-ranges" aria-label="Candidate chart range">
              {RANGES.map((value) => (
                <button key={value} type="button" className={range === value ? "on" : ""} onClick={() => setRange(value)}>
                  {value}
                </button>
              ))}
            </div>
            {chart.isError ? (
              <div className="inspector-source failure">
                <span className="led fault" />
                <div><b>Market chart unavailable</b><p>{sourceError(chart.error)}</p></div>
                <button type="button" onClick={() => chart.refetch()}>Retry</button>
              </div>
            ) : chart.isLoading ? (
              <div className="inspector-source loading"><span className="led warn" />Reading market chart…</div>
            ) : chart.data && chart.data.data.length >= 2 ? (
              <PositionPriceChart chart={chart.data} position={null} />
            ) : (
              <div className="inspector-empty">No priced intervals returned for this range.</div>
            )}
          </>
        ) : null}

        {section === "company" ? (
          <>
            <header className="inspector-section-head">
              <span className="microlabel">Issuer profile</span>
              <p>Company fields from the existing position-info source.</p>
            </header>
            {info.isError ? (
              <div className="inspector-source failure">
                <span className="led fault" />
                <div><b>Company information unavailable</b><p>{sourceError(info.error)}</p></div>
                <button type="button" onClick={() => info.refetch()}>Retry</button>
              </div>
            ) : info.isLoading ? (
              <div className="inspector-source loading"><span className="led warn" />Reading company information…</div>
            ) : info.data ? (
              <>
                <div className="company-identity">
                  <h3>{info.data.name || ticker}</h3>
                  <p>{info.data.description || "Company description unavailable."}</p>
                  {info.data.website ? <a href={info.data.website} target="_blank" rel="noreferrer">Visit company website ↗</a> : null}
                </div>
                <div className="inspector-facts company">
                  <Fact label="Sector" value={info.data.sector || "Unavailable"} />
                  <Fact label="Industry" value={info.data.industry || "Unavailable"} />
                  <Fact label="Market cap" value={info.data.market_cap == null ? "Unavailable" : usd(info.data.market_cap, { compact: true })} />
                  <Fact label="Analyst rating" value={info.data.analyst_rating || "Unavailable"} />
                  <Fact label="52-week high" value={info.data.week_52_high == null ? "Unavailable" : usd(info.data.week_52_high, { cents: true })} />
                  <Fact label="52-week low" value={info.data.week_52_low == null ? "Unavailable" : usd(info.data.week_52_low, { cents: true })} />
                </div>
              </>
            ) : null}
          </>
        ) : null}

        {section === "action" ? (
          <>
            <header className="inspector-section-head">
              <span className="microlabel">Protected action</span>
              <p>Manual Buy is operator-initiated and remains outside the current PM proposal batch.</p>
            </header>
            <div className="inspector-action-boundary">
              <span className="led warn" />
              <div>
                <b>No trade executes directly from candidate evidence.</b>
                <p>Manual Buy uses a fresh quote, review, and explicit confirmation before mutation.</p>
              </div>
            </div>
            <div className="inspector-action-list">
              <a href={to.manualTrade(pid, "buy", ticker)}>
                Manual Buy <span>Protected workflow →</span>
              </a>
            </div>
          </>
        ) : null}
      </section>
    </ContextDrawer>
  );
}
