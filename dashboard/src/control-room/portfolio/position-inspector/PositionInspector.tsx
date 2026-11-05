import {
  useMemo,
  useState,
  type KeyboardEvent as ReactKeyboardEvent,
  type ReactNode,
} from "react";
import type {
  Position,
  TickerInfo,
  TradeRationale,
  Transaction,
} from "../../../lib/types";
import { pct, sgn, usd } from "../../lib/format";
import {
  useDeskState,
  useLineageSummary,
  usePortfolioRisk,
  usePortfolioWarnings,
  usePositionChart,
  usePositionRationale,
  useTickerDecisions,
  useTickerInfo,
} from "../../lib/hooks";
import { to, type PortfolioWorkspace } from "../../router";
import ContextDrawer from "../../shell/ContextDrawer";
import {
  bookDateMs,
  heldDays,
  INSPECTOR_SECTIONS,
  marketTimeMilliseconds,
  moveInspectorSection,
  operativeStop,
  positionAllocation,
  quoteIntegrity,
  tickerTransactions,
  transactionContext,
  type InspectorSection,
} from "./derive";
import PositionPriceChart from "./PositionPriceChart";

const CHART_RANGES = ["1D", "5D", "1M", "3M", "YTD", "ALL"] as const;

function errorText(error: unknown): string {
  return error instanceof Error ? error.message : "The source did not return usable data.";
}

function fmtDate(value: string | null | undefined, withTime = false): string {
  if (!value) return "Unavailable";
  const date = new Date(bookDateMs(value));
  if (!Number.isFinite(date.getTime())) return "Unavailable";
  return date.toLocaleString(undefined, {
    month: "short",
    day: "numeric",
    year: "numeric",
    ...(withTime ? { hour: "numeric", minute: "2-digit" } : {}),
  });
}

function fmtChartTime(value: number | undefined): string {
  if (value == null || !Number.isFinite(value)) return "Timestamp unavailable";
  const milliseconds = marketTimeMilliseconds(value);
  if (milliseconds == null) return "Timestamp unavailable";
  return fmtDate(new Date(milliseconds).toISOString(), true);
}

function fmtMarketCap(value: number | null): string {
  if (value == null || !Number.isFinite(value)) return "Unavailable";
  if (Math.abs(value) >= 1e12) return `$${(value / 1e12).toFixed(2)}T`;
  if (Math.abs(value) >= 1e9) return `$${(value / 1e9).toFixed(2)}B`;
  if (Math.abs(value) >= 1e6) return `$${(value / 1e6).toFixed(1)}M`;
  return usd(value);
}

function fmtNumber(value: number | null, suffix = ""): string {
  return value == null || !Number.isFinite(value)
    ? "Unavailable"
    : `${value.toLocaleString()}${suffix}`;
}

function isRationale(value: unknown): value is TradeRationale {
  return (
    !!value &&
    typeof value === "object" &&
    "ai_reasoning" in value &&
    typeof (value as TradeRationale).ai_reasoning === "string"
  );
}

function SourceFailure({
  source,
  error,
  retry,
}: {
  source: string;
  error: unknown;
  retry: () => void;
}) {
  return (
    <div className="inspector-source failure" role="status">
      <span className="led fault" aria-hidden="true" />
      <div>
        <b>{source} unavailable</b>
        <p>{errorText(error)}</p>
      </div>
      <button type="button" onClick={retry}>
        Retry
      </button>
    </div>
  );
}

function SourceLoading({ source }: { source: string }) {
  return (
    <div className="inspector-source loading" role="status">
      <span className="led warn" aria-hidden="true" />
      <span>Reading {source}…</span>
    </div>
  );
}

function EmptyEvidence({ children }: { children: ReactNode }) {
  return <div className="inspector-empty">{children}</div>;
}

function SectionHead({
  label,
  detail,
}: {
  label: string;
  detail: string;
}) {
  return (
    <header className="inspector-section-head">
      <span className="microlabel">{label}</span>
      <p>{detail}</p>
    </header>
  );
}

function Fact({
  label,
  value,
  tone,
}: {
  label: string;
  value: ReactNode;
  tone?: string;
}) {
  return (
    <div className={`inspector-fact${tone ? ` ${tone}` : ""}`}>
      <span>{label}</span>
      <b>{value}</b>
    </div>
  );
}

function PositionSection({
  position,
  state,
  stateLoading,
  stateError,
  retryState,
}: {
  position: Position | null;
  state: ReturnType<typeof useDeskState>["data"];
  stateLoading: boolean;
  stateError: unknown;
  retryState: () => void;
}) {
  if (stateError) {
    return <SourceFailure source="portfolio state" error={stateError} retry={retryState} />;
  }
  if (stateLoading || !state) return <SourceLoading source="portfolio state" />;
  if (!position) {
    return (
      <EmptyEvidence>
        This ticker is not in the current book. Candidate-specific evidence arrives with the
        Watchlist workspace in Stage 4.4.
      </EmptyEvidence>
    );
  }
  const allocation = positionAllocation(position, state);
  const quote = quoteIntegrity(state, position);
  const held = heldDays(position.entry_date);
  return (
    <>
      <SectionHead
        label="Verified Holding"
        detail="Current portfolio state. Values are not filled when the quote contract is missing."
      />
      <div className={`quote-integrity ${quote.state}`}>
        <span className={`led ${quote.state === "current" ? "ok" : "warn"}`} aria-hidden="true" />
        <b>{quote.label}</b>
        <span>Book read {fmtDate(state.timestamp, true)}</span>
      </div>
      <div className="inspector-facts primary">
        <Fact
          label="Current Price"
          value={position.current_price > 0 ? usd(position.current_price, { cents: true }) : "Unavailable"}
        />
        <Fact label="Shares" value={fmtNumber(position.shares)} />
        <Fact label="Average Cost" value={usd(position.avg_cost_basis, { cents: true })} />
        <Fact label="Market Value" value={usd(position.market_value)} />
        <Fact
          label="Unrealized P&L"
          value={`${usd(position.unrealized_pnl, { sign: true })} · ${pct(position.unrealized_pnl_pct)}`}
          tone={sgn(position.unrealized_pnl)}
        />
        <Fact
          label="Today"
          value={(() => {
            const dayPct = position.regular_session_change_pct ?? position.day_change_pct;
            const dayUsd = position.regular_session_change ?? position.day_change;
            if (dayPct == null) return "Unavailable";
            return `${pct(dayPct, { dp: 2 })}${dayUsd == null ? "" : ` · ${usd(dayUsd, { cents: true, sign: true })}`}`;
          })()}
          tone={(() => {
            const dayPct = position.regular_session_change_pct ?? position.day_change_pct;
            return dayPct == null ? undefined : sgn(dayPct);
          })()}
        />
        {position.extended_hours_change_pct ? (
          <Fact
            label="After Hours"
            value={`${pct(position.extended_hours_change_pct, { dp: 2 })}${
              position.extended_hours_change == null ? "" : ` · ${usd(position.extended_hours_change, { cents: true, sign: true })}`
            }`}
            tone={sgn(position.extended_hours_change_pct)}
          />
        ) : null}
      </div>
      <div className="inspector-context-line">
        <Fact
          label="Total-Equity Allocation"
          value={allocation.equityPct == null ? "Unavailable" : pct(allocation.equityPct, { sign: false })}
        />
        <Fact
          label="Invested-Book Concentration"
          value={allocation.investedPct == null ? "Unavailable" : pct(allocation.investedPct, { sign: false })}
        />
        <Fact label="Held" value={held == null ? "Unavailable" : `${held} days`} />
        <Fact label="Entered" value={fmtDate(position.entry_date)} />
      </div>
    </>
  );
}

function ChartSection({
  range,
  setRange,
  chartQuery,
  position,
}: {
  range: string;
  setRange: (range: string) => void;
  chartQuery: ReturnType<typeof usePositionChart>;
  position: Position | null;
}) {
  const lastPoint = chartQuery.data?.data.at(-1);
  return (
    <>
      <SectionHead
        label="Market Record"
        detail="OHLC intervals, moving averages, and the book’s entry, target, and operative stop."
      />
      <div className="position-chart-ranges" aria-label="Chart Range">
        {CHART_RANGES.map((value) => (
          <button
            key={value}
            type="button"
            className={range === value ? "on" : ""}
            aria-pressed={range === value}
            onClick={() => setRange(value)}
          >
            {value}
          </button>
        ))}
        <span>{chartQuery.data ? `Through ${fmtChartTime(lastPoint?.time)}` : "Market source"}</span>
      </div>
      {chartQuery.isError ? (
        <SourceFailure source="market chart" error={chartQuery.error} retry={() => chartQuery.refetch()} />
      ) : chartQuery.isLoading ? (
        <SourceLoading source="market chart" />
      ) : chartQuery.data && chartQuery.data.data.length >= 2 ? (
        <PositionPriceChart chart={chartQuery.data} position={position} />
      ) : (
        <EmptyEvidence>
          No priced intervals were returned for this ticker and range. The chart is intentionally
          blank.
        </EmptyEvidence>
      )}
    </>
  );
}

function ThesisSection({
  rationale,
  rationaleQuery,
  transactions,
}: {
  rationale: TradeRationale | null;
  rationaleQuery: ReturnType<typeof usePositionRationale>;
  transactions: Transaction[];
}) {
  const latestBuy = transactions.find((row) => row.action === "BUY");
  const latestSell = transactions.find((row) => row.action === "SELL");
  return (
    <>
      <SectionHead
        label="PM evidence"
        detail="The recorded thesis and transaction context—never generated as filler by this surface."
      />
      {rationale ? (
        <div className="inspector-thesis">
          <blockquote>{rationale.ai_reasoning}</blockquote>
          <dl>
            <div><dt>PM decision</dt><dd>{rationale.ai_decision}</dd></div>
            <div>
              <dt>Confidence</dt>
              <dd>
                {rationale.ai_confidence == null
                  ? "Unavailable"
                  : pct(rationale.ai_confidence * 100, { sign: false })}
              </dd>
            </div>
            <div><dt>Quant Record</dt><dd>{rationale.quant_reason || "Unavailable"}</dd></div>
            <div><dt>Regime</dt><dd>{rationale.regime || "Unavailable"}</dd></div>
          </dl>
          {rationale.mandate_fit ? (
            <div className="mandate-evidence">
              <span className="microlabel">Mandate Fit</span>
              <p>{rationale.mandate_fit.reasoning}</p>
              {rationale.mandate_fit.dna_quote ? <q>{rationale.mandate_fit.dna_quote}</q> : null}
            </div>
          ) : null}
          {rationale.top_factors?.length ? (
            <div className="inspector-factor-strip">
              {rationale.top_factors.map((factor) => (
                <span key={factor.name}>
                  {factor.name} <b>{factor.score.toFixed(2)}</b>
                </span>
              ))}
            </div>
          ) : null}
        </div>
      ) : rationaleQuery.isLoading ? (
        <SourceLoading source="position rationale" />
      ) : rationaleQuery.isError ? (
        <SourceFailure
          source="position rationale"
          error={rationaleQuery.error}
          retry={() => rationaleQuery.refetch()}
        />
      ) : (
        <EmptyEvidence>
          No structured position rationale is recorded for this holding. This is an unavailable
          source, not a neutral thesis.
        </EmptyEvidence>
      )}
      <div className="inspector-evidence-ledger">
        <div>
          <span className="microlabel">Latest Entry Context</span>
          <p>{transactionContext(latestBuy, "No buy rationale is present in the loaded transaction record.")}</p>
          {latestBuy ? <small>{fmtDate(latestBuy.date, true)}</small> : null}
        </div>
        <div>
          <span className="microlabel">Latest Sell Reasoning</span>
          <p>{transactionContext(latestSell, "No sell reasoning is present for this ticker.")}</p>
          {latestSell ? <small>{fmtDate(latestSell.date, true)}</small> : null}
        </div>
      </div>
    </>
  );
}

function RiskSection({
  position,
  state,
  riskQuery,
  warningsQuery,
  ticker,
}: {
  position: Position | null;
  state: ReturnType<typeof useDeskState>["data"];
  riskQuery: ReturnType<typeof usePortfolioRisk>;
  warningsQuery: ReturnType<typeof usePortfolioWarnings>;
  ticker: string;
}) {
  const stop = position ? operativeStop(position) : null;
  const quote = position && state ? quoteIntegrity(state, position) : null;
  const warnings = (warningsQuery.data ?? []).filter((warning) =>
    `${warning.title} ${warning.description}`.toUpperCase().includes(ticker),
  );
  return (
    <>
      <SectionHead
        label="Operative Risk"
        detail="Position controls first; portfolio-level risk supplies context, not a substitute."
      />
      {position ? (
        <>
          <div className="inspector-facts primary risk">
            <Fact
              label="Operative Stop"
              value={stop?.price == null ? "Not armed" : usd(stop.price, { cents: true })}
            />
            <Fact label="Stop Type" value={stop?.type ?? "Unavailable"} />
            <Fact
              label="Distance"
              value={stop?.distancePct == null ? "Unavailable" : `−${Math.abs(stop.distancePct).toFixed(1)}%`}
              tone={stop?.distancePct != null && stop.distancePct < 6.5 ? "neg" : undefined}
            />
            <Fact
              label="Target"
              value={position.take_profit > 0 ? usd(position.take_profit, { cents: true }) : "Not set"}
            />
          </div>
          {quote && quote.state !== "current" ? (
            <div className={`quote-integrity ${quote.state}`}>
              <span className="led warn" aria-hidden="true" />
              <b>{quote.label}</b>
              <span>Risk distances may not reflect a live quote.</span>
            </div>
          ) : null}
        </>
      ) : (
        <EmptyEvidence>No held-position risk controls are available for this ticker.</EmptyEvidence>
      )}
      {riskQuery.isError ? (
        <SourceFailure source="risk scoreboard" error={riskQuery.error} retry={() => riskQuery.refetch()} />
      ) : riskQuery.isLoading ? (
        <SourceLoading source="risk scoreboard" />
      ) : riskQuery.data ? (
        <div className="risk-score-line">
          <strong>{riskQuery.data.overall_score.toFixed(0)}</strong>
          <div>
            <span>{riskQuery.data.risk_level}</span>
            <p>{riskQuery.data.narrative}</p>
          </div>
        </div>
      ) : null}
      {warningsQuery.isError ? (
        <SourceFailure source="risk warnings" error={warningsQuery.error} retry={() => warningsQuery.refetch()} />
      ) : warningsQuery.isLoading ? (
        <SourceLoading source="risk warnings" />
      ) : warnings.length ? (
        <div className="ticker-warnings">
          {warnings.map((warning) => (
            <article key={warning.id} className={warning.severity}>
              <span>{warning.severity}</span>
              <b>{warning.title}</b>
              <p>{warning.description}</p>
            </article>
          ))}
        </div>
      ) : (
        <div className="inspector-source nominal">
          <span className="led ok" aria-hidden="true" />
          <span>No ticker-specific warnings in the current warning contract.</span>
        </div>
      )}
    </>
  );
}

function CompanySection({
  infoQuery,
  ticker,
}: {
  infoQuery: ReturnType<typeof useTickerInfo>;
  ticker: string;
}) {
  if (infoQuery.isError) {
    return <SourceFailure source="company information" error={infoQuery.error} retry={() => infoQuery.refetch()} />;
  }
  if (infoQuery.isLoading) return <SourceLoading source="company information" />;
  const info: TickerInfo | undefined = infoQuery.data;
  if (!info) return <EmptyEvidence>No company profile was returned for {ticker}.</EmptyEvidence>;
  return (
    <>
      <SectionHead
        label="Issuer Profile"
        detail="Fundamental fields supplied by the existing position-info contract."
      />
      <div className="company-identity">
        <h3>{info.name || ticker}</h3>
        <p>{info.description || "Company description unavailable from the current source."}</p>
        {info.website ? (
          <a href={info.website} target="_blank" rel="noreferrer">Visit company website ↗</a>
        ) : null}
      </div>
      <div className="inspector-facts company">
        <Fact label="Sector" value={info.sector || "Unavailable"} />
        <Fact label="Industry" value={info.industry || "Unavailable"} />
        <Fact label="Market Cap" value={fmtMarketCap(info.market_cap)} />
        <Fact label="Employees" value={fmtNumber(info.employees)} />
        <Fact label="Trailing P/E" value={fmtNumber(info.trailing_pe)} />
        <Fact label="Forward P/E" value={fmtNumber(info.forward_pe)} />
        <Fact label="52-Week High" value={info.week_52_high == null ? "Unavailable" : usd(info.week_52_high, { cents: true })} />
        <Fact label="52-Week Low" value={info.week_52_low == null ? "Unavailable" : usd(info.week_52_low, { cents: true })} />
        <Fact label="Analyst Target" value={info.analyst_target == null ? "Unavailable" : usd(info.analyst_target, { cents: true })} />
        <Fact label="Analyst Rating" value={info.analyst_rating || "Unavailable"} />
        <Fact label="Beta" value={fmtNumber(info.beta)} />
        <Fact label="Float" value="Not provided by current contract" />
      </div>
    </>
  );
}

function TransactionRow({ transaction }: { transaction: Transaction }) {
  return (
    <article className="inspector-transaction">
      <div>
        <b className={transaction.action === "BUY" ? "pos" : "neg"}>{transaction.action}</b>
        <span>{fmtDate(transaction.date, true)}</span>
      </div>
      <div>
        <span>{fmtNumber(transaction.shares)} shares</span>
        <span>{usd(transaction.price, { cents: true })}</span>
        <span>{usd(transaction.total_value)}</span>
      </div>
      <p>{transactionContext(transaction, "No transaction rationale recorded.")}</p>
    </article>
  );
}

function RecordSection({
  transactions,
  decisionsQuery,
  lineageQuery,
  pid,
  ticker,
}: {
  transactions: Transaction[];
  decisionsQuery: ReturnType<typeof useTickerDecisions>;
  lineageQuery: ReturnType<typeof useLineageSummary>;
  pid: string;
  ticker: string;
}) {
  return (
    <>
      <SectionHead
        label="Evidence Ledger"
        detail="Book transactions, PM decision cycles, and ticker lineage remain separately attributable."
      />
      <div className="record-summary-line">
        <b>{transactions.length}</b>
        <span>loaded transactions for {ticker}</span>
        <a href={to.intelligence(pid, "learning")}>Open full lineage →</a>
      </div>
      {transactions.length ? (
        <div className="inspector-transactions">
          {transactions.slice(0, 10).map((transaction) => (
            <TransactionRow key={transaction.transaction_id} transaction={transaction} />
          ))}
        </div>
      ) : (
        <EmptyEvidence>No transactions for this ticker are present in the loaded state record.</EmptyEvidence>
      )}
      <div className="record-source">
        <span className="microlabel">Decision Traces</span>
        {decisionsQuery.isError ? (
          <SourceFailure source="ticker decision traces" error={decisionsQuery.error} retry={() => decisionsQuery.refetch()} />
        ) : decisionsQuery.isLoading ? (
          <SourceLoading source="ticker decision traces" />
        ) : decisionsQuery.data?.traces.length ? (
          decisionsQuery.data.traces.slice(0, 8).map((trace) => (
            <a className="trace-row" key={trace.trace_id} href={to.intelligence(pid, "record")}>
              <span>{fmtDate(trace.timestamp, true)}</span>
              <b>{trace.mode} · {trace.branch}</b>
              <code>{trace.trace_id}</code>
            </a>
          ))
        ) : (
          <EmptyEvidence>No decision trace currently references {ticker}.</EmptyEvidence>
        )}
      </div>
      <div className="record-source">
        <span className="microlabel">Lineage Summary</span>
        {lineageQuery.isError ? (
          <SourceFailure source="ticker lineage" error={lineageQuery.error} retry={() => lineageQuery.refetch()} />
        ) : lineageQuery.isLoading ? (
          <SourceLoading source="ticker lineage" />
        ) : lineageQuery.data ? (
          <div className="lineage-facts">
            <Fact label="First Seen" value={fmtDate(lineageQuery.data.first_seen)} />
            <Fact label="First Bought" value={fmtDate(lineageQuery.data.first_bought)} />
            <Fact label="Last Traded" value={fmtDate(lineageQuery.data.last_traded)} />
            <Fact label="Closed Trades" value={fmtNumber(lineageQuery.data.total_trades)} />
            <Fact
              label="Realized P&L"
              value={usd(lineageQuery.data.total_pnl, { sign: true })}
              tone={sgn(lineageQuery.data.total_pnl)}
            />
            <Fact label="Status" value={lineageQuery.data.current_status} />
          </div>
        ) : (
          <EmptyEvidence>No lineage summary is available for {ticker}.</EmptyEvidence>
        )}
      </div>
    </>
  );
}

function ActionsSection({ held, pid, ticker }: { held: boolean; pid: string; ticker: string }) {
  return (
    <>
      <SectionHead
        label="Protected Actions"
        detail="Trading controls leave this evidence surface and pass through the Manual Trade review and confirmation boundary."
      />
      <div className="inspector-action-boundary">
        <span className="led warn" aria-hidden="true" />
        <div>
          <b>No trade executes directly from this inspector.</b>
          <p>
            Manual trades are operator-initiated, use a fresh quote, and require explicit review
            and confirmation before any portfolio mutation.
          </p>
        </div>
      </div>
      <div className="inspector-action-list">
        {held ? (
          <a href={to.manualTrade(pid, "sell", ticker)}>
            Manual Sell <span>Protected workflow →</span>
          </a>
        ) : (
          <span className="disabled-action">Manual Sell <i>Position not held</i></span>
        )}
        <a href={to.manualTrade(pid, "buy", ticker)}>
          {held ? "Manual Buy / Add" : "Manual Buy"} <span>Protected workflow →</span>
        </a>
      </div>
    </>
  );
}

export default function PositionInspector({
  pid,
  ticker: tickerProp,
  workspace,
}: {
  pid: string;
  ticker: string;
  workspace: PortfolioWorkspace;
}) {
  const ticker = tickerProp.toUpperCase();
  const [section, setSection] = useState<InspectorSection>("position");
  const [range, setRange] = useState("1M");
  const stateQuery = useDeskState(pid);
  const infoQuery = useTickerInfo(pid, ticker);
  const rationaleQuery = usePositionRationale(pid, ticker);
  const chartQuery = usePositionChart(ticker, range);
  const decisionsQuery = useTickerDecisions(pid, ticker);
  const lineageQuery = useLineageSummary(pid, ticker);
  const riskQuery = usePortfolioRisk(pid);
  const warningsQuery = usePortfolioWarnings(pid);
  const state = stateQuery.data;
  const position = state?.positions.find((row) => row.ticker.toUpperCase() === ticker) ?? null;
  const transactions = useMemo(
    () => tickerTransactions(state?.transactions ?? [], ticker),
    [state?.transactions, ticker],
  );
  const stateRationale = state?.position_rationales?.[ticker];
  const rationale = isRationale(stateRationale)
    ? stateRationale
    : isRationale(rationaleQuery.data)
      ? rationaleQuery.data
      : null;
  const companyName =
    infoQuery.data?.name && infoQuery.data.name.toUpperCase() !== ticker
      ? infoQuery.data.name
      : null;

  const onTabKey = (
    event: ReactKeyboardEvent<HTMLButtonElement>,
    current: InspectorSection,
  ) => {
    if (
      event.key !== "ArrowLeft" &&
      event.key !== "ArrowRight" &&
      event.key !== "Home" &&
      event.key !== "End"
    ) {
      return;
    }
    event.preventDefault();
    const next = moveInspectorSection(current, event.key);
    setSection(next);
    requestAnimationFrame(() => {
      document.querySelector<HTMLButtonElement>(`[data-inspector-tab="${next}"]`)?.focus();
    });
  };

  return (
    <ContextDrawer
      eyebrow={workspace === "watchlist" && !position ? "Candidate evidence" : "Position inspector"}
      title={ticker}
      meta="Evidence · protected actions"
      backHref={to.workspace(pid, workspace)}
      className="position-inspector-drawer"
    >
      <div className="position-inspector-mast">
        <div>
          <span>{companyName || (infoQuery.isLoading ? "Reading company record…" : "Company name unavailable")}</span>
          <b>
            {position && position.current_price > 0
              ? usd(position.current_price, { cents: true })
              : "QUOTE —"}
          </b>
        </div>
        {position ? (
          <span className={sgn(position.unrealized_pnl)}>
            {usd(position.unrealized_pnl, { sign: true })} · {pct(position.unrealized_pnl_pct)}
          </span>
        ) : (
          <span className="muted">NOT HELD</span>
        )}
      </div>
      <nav className="position-inspector-tabs" role="tablist" aria-label={`${ticker} evidence`}>
        {INSPECTOR_SECTIONS.map((value) => (
          <button
            key={value}
            type="button"
            role="tab"
            id={`position-inspector-tab-${value}`}
            aria-selected={section === value}
            aria-controls="position-inspector-panel"
            tabIndex={section === value ? 0 : -1}
            className={section === value ? "on" : ""}
            data-inspector-tab={value}
            onClick={() => setSection(value)}
            onKeyDown={(event) => onTabKey(event, value)}
          >
            {value}
          </button>
        ))}
      </nav>
      <section
        id="position-inspector-panel"
        className="position-inspector-panel"
        role="tabpanel"
        aria-labelledby={`position-inspector-tab-${section}`}
      >
        {section === "position" ? (
          <PositionSection
            position={position}
            state={state}
            stateLoading={stateQuery.isLoading}
            stateError={stateQuery.error}
            retryState={() => stateQuery.refetch()}
          />
        ) : null}
        {section === "chart" ? (
          <ChartSection range={range} setRange={setRange} chartQuery={chartQuery} position={position} />
        ) : null}
        {section === "thesis" ? (
          <ThesisSection
            rationale={rationale}
            rationaleQuery={rationaleQuery}
            transactions={transactions}
          />
        ) : null}
        {section === "risk" ? (
          <RiskSection
            position={position}
            state={state}
            riskQuery={riskQuery}
            warningsQuery={warningsQuery}
            ticker={ticker}
          />
        ) : null}
        {section === "company" ? <CompanySection infoQuery={infoQuery} ticker={ticker} /> : null}
        {section === "record" ? (
          <RecordSection
            transactions={transactions}
            decisionsQuery={decisionsQuery}
            lineageQuery={lineageQuery}
            pid={pid}
            ticker={ticker}
          />
        ) : null}
        {section === "actions" ? <ActionsSection held={!!position} pid={pid} ticker={ticker} /> : null}
      </section>
    </ContextDrawer>
  );
}
