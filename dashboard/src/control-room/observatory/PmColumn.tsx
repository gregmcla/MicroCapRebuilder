/** The PM's side of the Analyze screen. It follows the run: what the PM will
 * receive, what it is thinking, then the decision it wrote. Read-only: the
 * only way forward is the review link, never an approval here. */
import { useEffect, useRef, useState, type Ref } from "react";
import type { PortfolioState, WatchlistData } from "../../lib/types";
import type { DecisionTraceDoc, PendingSlot } from "../lib/types";
import { mss, num, usd } from "../lib/format";
import { to, type AnalysisMode } from "../router";
import { useTickerInfo } from "../lib/hooks";
import type { AttentionBeat } from "./attentionModel";
import {
  type FieldCandidate,
  type FieldProjection,
  type FieldProposal,
  type PmDecision,
} from "./fieldModel";

export type PmView = "pending" | "before" | "thinking" | "decision" | "failed";
type TraceStep = NonNullable<DecisionTraceDoc["steps"]>[number];

interface Narrative {
  available: boolean;
  playing: boolean;
  viewing: boolean;
  progress: string;
  toggle: () => void;
  stop: () => void;
}
interface Props {
  pid: string;
  mode: AnalysisMode;
  view: PmView;
  running: boolean;
  waiting: boolean;
  loading: boolean;
  sealing: boolean;
  isComplete: boolean;
  isHold: boolean;
  fallback: boolean;
  fallbackReason: string;
  failure: string;
  /** The provider's thinking summary (live window, or retained after the run). */
  thinking: string;
  /** The retained summary, or the journal draft when no summary was kept. */
  recordedText: string;
  recordedLabel: string;
  /** The text paced playback walks through (it lights the field). */
  narrativeText: string;
  outputChars: number | null;
  typicalCall?: { p25: number; p75: number; n: number } | null;
  decision: PmDecision;
  proposals: FieldProposal[];
  pendingTickers: { ticker: string; action: string }[];
  projection: FieldProjection;
  showProposed: boolean;
  packet?: PendingSlot;
  packetStatus: string;
  readyCount: number;
  attempts: TraceStep[];
  traceId?: string;
  book?: PortfolioState;
  candidates: FieldCandidate[];
  candidateCount: number | null;
  watchlist?: WatchlistData;
  known: Set<string>;
  held: string[];
  mentions: string[];
  beat: AttentionBeat | null;
  narrative: Narrative;
  selected: string | null;
  browsing: boolean;
  onSelect: (ticker: string) => void;
  onCloseCard: () => void;
  onBrowse: (open: boolean) => void;
  columnRef?: Ref<HTMLElement>;
}

const TOKEN = /(\$?\b[A-Z][A-Z0-9]*(?:[.-][A-Z0-9]+)*\b)/g;
// Common prose acronyms need an explicit $ marker (matches textMentions).
const PROSE = new Set(["IT", "ON", "ALL", "ARE", "FOR", "PM", "AI", "EV", "CASH"]);
const statusLabel: Record<FieldProposal["status"], string> = {
  passed: "Validated",
  modified: "Modified",
  rejected: "Rejected",
  unverified: "Unverified",
};

function Marked({
  text,
  known,
  onSelect,
}: {
  text: string;
  known: Set<string>;
  onSelect: (ticker: string) => void;
}) {
  return (
    <>
      {text.split(TOKEN).map((part, i) => {
        const ticker = part.replace(/^\$/, "");
        const isTicker =
          i % 2 === 1 &&
          known.has(ticker) &&
          (part.startsWith("$") || (ticker.length > 1 && !PROSE.has(ticker)));
        return isTicker ? (
          <button
            type="button"
            key={i}
            className="pm-ticker"
            onClick={() => onSelect(ticker)}
          >
            {part}
          </button>
        ) : (
          part
        );
      })}
    </>
  );
}

/** Prose with tickers made selectable and the current narrative beat lit. */
function PmProse({
  text,
  known,
  beat,
  onSelect,
  beatRef,
}: {
  text: string;
  known: Set<string>;
  beat: AttentionBeat | null;
  onSelect: (ticker: string) => void;
  beatRef?: Ref<HTMLElement>;
}) {
  const at = beat ? text.lastIndexOf(beat.text) : -1;
  if (!beat || at < 0)
    return (
      <div className="pm-prose">
        <Marked text={text} known={known} onSelect={onSelect} />
      </div>
    );
  return (
    <div className="pm-prose">
      <Marked text={text.slice(0, at)} known={known} onSelect={onSelect} />
      <mark className="pm-beat" ref={beatRef}>
        <Marked text={beat.text} known={known} onSelect={onSelect} />
      </mark>
      <Marked
        text={text.slice(at + beat.text.length)}
        known={known}
        onSelect={onSelect}
      />
    </div>
  );
}

function bookShare(p: FieldProposal, equity: number): string {
  return p.shares !== null && p.price !== null && equity > 0
    ? `${((100 * p.shares * p.price) / equity).toFixed(1)}%`
    : "—";
}
function firstSentence(text: string): string {
  const match = text.match(/^.+?[.!?](?=\s+[A-Z"“(]|\s*$)/);
  return (match?.[0] ?? text).trim();
}

function ProposalDetail({
  p,
  packet,
}: {
  p: FieldProposal;
  packet?: PendingSlot;
}) {
  return (
    <div className="pm-trade-detail">
      <p className="pm-terms">
        {p.action} {p.shares === null ? "—" : num(p.shares)} shares
        {p.price === null ? "" : ` at ${usd(p.price, { cents: true })}`}
      </p>
      {p.rationale ? (
        <>
          <h4>PM rationale</h4>
          <p>{p.rationale}</p>
        </>
      ) : null}
      <h4>Validator</h4>
      <p>{p.validation}</p>
      {packet && !p.inPacket && (
        <small>Recorded result · not in the current review packet</small>
      )}
      <code>{p.id}</code>
    </div>
  );
}

function TradeList({
  proposals,
  equity,
  packet,
  onSelect,
}: {
  proposals: FieldProposal[];
  equity: number;
  packet?: PendingSlot;
  onSelect: (ticker: string) => void;
}) {
  return (
    <ul className="pm-trades" aria-label="Proposed trades">
      {proposals.map((p) => (
        <li key={p.id} className={`pm-trade ${p.status}`}>
          <details>
            <summary>
              <span className="pm-trade-action">{p.action || "—"}</span>
              <b>{p.ticker}</b>
              <span className="pm-trade-why">
                {p.rationale ? firstSentence(p.rationale) : p.validation}
              </span>
              <span className="pm-trade-size">{bookShare(p, equity)}</span>
              <span className="pm-trade-status">{statusLabel[p.status]}</span>
            </summary>
            <ProposalDetail p={p} packet={packet} />
            <button
              type="button"
              className="pm-link"
              onClick={() => onSelect(p.ticker)}
            >
              Open {p.ticker}
            </button>
          </details>
        </li>
      ))}
    </ul>
  );
}

function Usage({ attempts }: { attempts: TraceStep[] }) {
  const measured = (value: unknown) =>
    typeof value === "number" ? num(value) : "unavailable";
  return (
    <>
      {attempts.map((attempt, index) => {
        const usage = attempt.usage as Record<string, unknown> | undefined;
        return (
          <p className="pm-usage" key={`usage-${index}`}>
            Attempt {index + 1} · {String(attempt.finish_reason || "unknown")}
            {typeof attempt.model === "string" ? ` · ${attempt.model}` : ""}
            {typeof attempt.duration_ms === "number"
              ? ` · ${mss(attempt.duration_ms / 1000)}`
              : ""}
            <br />
            Input {measured(usage?.input_tokens)} · Cache read{" "}
            {measured(usage?.cache_read_input_tokens)} · Cache write{" "}
            {measured(usage?.cache_creation_input_tokens)}
            <br />
            Total output {measured(attempt.response_token_count)} /{" "}
            {measured(attempt.max_tokens)} tokens · Visible{" "}
            {measured(attempt.response_char_count)} characters
            <br />
            Thinking-token split unavailable ·{" "}
            {String(attempt.effort || "effort not recorded")}
          </p>
        );
      })}
    </>
  );
}

function CompanyFacts({ pid, ticker }: { pid: string; ticker: string }) {
  const info = useTickerInfo(pid, ticker);
  if (info.isLoading) return <p className="pm-quiet">Loading company details…</p>;
  if (info.isError || !info.data)
    return (
      <p className="pm-quiet">
        Company details are unavailable right now.{" "}
        <button type="button" className="pm-link" onClick={() => info.refetch()}>
          Retry
        </button>
      </p>
    );
  const d = info.data;
  const money = (v: number | null, cents = false) => (v == null ? "—" : usd(v, cents ? { cents: true } : { compact: true }));
  const facts: [string, string][] = [
    ["Sector", d.sector || "—"],
    ["Industry", d.industry || "—"],
    ["Market cap", d.market_cap == null ? "—" : d.market_cap >= 1e9 ? `$${(d.market_cap / 1e9).toFixed(1)}B` : money(d.market_cap)],
    ["Forward P/E", d.forward_pe == null ? "—" : d.forward_pe.toFixed(1)],
    ["52-week range", d.week_52_low == null || d.week_52_high == null ? "—" : `${money(d.week_52_low, true)} – ${money(d.week_52_high, true)}`],
    [
      "Analysts",
      [
        d.analyst_rating && d.analyst_rating !== "none" ? d.analyst_rating.replace(/_/g, " ") : "",
        d.analyst_target != null ? `target ${money(d.analyst_target, true)}` : "",
      ]
        .filter(Boolean)
        .join(" · ") || "—",
    ],
  ];
  return (
    <section className="pm-company" aria-label={`About ${d.name || ticker}`}>
      {d.description ? <p className="pm-company-about">{d.description}</p> : <p className="pm-quiet">No company description available.</p>}
      <dl className="pm-company-facts">
        {facts.map(([label, value]) => (
          <div key={label}>
            <dt>{label}</dt>
            <dd>{value}</dd>
          </div>
        ))}
      </dl>
      {d.website && (
        <a className="pm-link" href={d.website} target="_blank" rel="noreferrer">
          Company website ↗
        </a>
      )}
    </section>
  );
}

function TickerCard({
  pid,
  ticker,
  proposals,
  candidates,
  watchlist,
  book,
  equity,
  packet,
}: {
  pid: string;
  ticker: string;
  proposals: FieldProposal[];
  candidates: FieldCandidate[];
  watchlist?: WatchlistData;
  book?: PortfolioState;
  equity: number;
  packet?: PendingSlot;
}) {
  const own = proposals.filter((p) => p.ticker === ticker);
  const candidate = candidates.find((c) => c.ticker === ticker);
  const watched = watchlist?.candidates.find((c) => c.ticker === ticker);
  const holding = book?.positions.find((p) => p.ticker === ticker);
  const info = useTickerInfo(pid, ticker);
  return (
    <section className="pm-card" aria-label={`${ticker} details`}>
      <h2 className="pm-card-title">{ticker}</h2>
      {info.data?.name && info.data.name !== ticker && <p className="pm-card-name">{info.data.name}</p>}
      <div className="pm-facts">
        {holding && (
          <span>
            Held <b>{usd(holding.market_value, { compact: true })}</b>
            {equity > 0
              ? ` · ${((100 * holding.market_value) / equity).toFixed(1)}% of book`
              : ""}
          </span>
        )}
        {candidate?.score != null && (
          <span>
            Raw score this run <b>{candidate.score.toFixed(1)}</b>
          </span>
        )}
        {watched && (
          <span>
            Raw score on the watchlist <b>{watched.score.toFixed(1)}</b>
          </span>
        )}
        {(candidate?.sector || watched?.sector) && (
          <span>{candidate?.sector || watched?.sector}</span>
        )}
      </div>
      {own.map((p) => (
        <article className={`pm-card-trade ${p.status}`} key={p.id}>
          <div className="pm-card-trade-head">
            <b>
              {p.action} {p.ticker}
            </b>
            <span>{statusLabel[p.status]}</span>
          </div>
          <ProposalDetail p={p} packet={packet} />
        </article>
      ))}
      <CompanyFacts pid={pid} ticker={ticker} />
    </section>
  );
}

function SecurityBrowser({
  watchlist,
  candidates,
  held,
  proposals,
  mentions,
  onSelect,
}: {
  watchlist?: WatchlistData;
  candidates: FieldCandidate[];
  held: string[];
  proposals: FieldProposal[];
  mentions: string[];
  onSelect: (ticker: string) => void;
}) {
  const [source, setSource] = useState<"watchlist" | "candidates" | "book">(
    candidates.length ? "candidates" : "watchlist",
  );
  const [query, setQuery] = useState("");
  const rows: { ticker: string; score: number | null; sector: string }[] =
    source === "watchlist"
      ? (watchlist?.candidates ?? [])
      : source === "candidates"
        ? candidates
        : held.map((ticker) => ({ ticker, score: null, sector: "" }));
  const list = rows.filter((c) =>
    `${c.ticker} ${c.sector}`.toLowerCase().includes(query.toLowerCase()),
  );
  return (
    <section className="pm-browser" aria-label="Securities">
      <div className="pm-browser-tools">
        <div role="group" aria-label="Security source">
          {(
            [
              ["candidates", "Run candidates", candidates.length],
              ["watchlist", "Watchlist", watchlist?.candidates.length ?? 0],
              ["book", "Book", held.length],
            ] as const
          ).map(([id, label, count]) => (
            <button
              type="button"
              key={id}
              aria-pressed={source === id}
              onClick={() => setSource(id)}
            >
              {label} <b>{count}</b>
            </button>
          ))}
        </div>
        <input
          type="search"
          value={query}
          onChange={(e) => setQuery(e.target.value)}
          placeholder="Find ticker or sector"
          aria-label="Search securities"
        />
      </div>
      <div className="pm-browser-names">
        {list.map((c) => (
          <button
            type="button"
            key={`${source}:${c.ticker}`}
            className={mentions.includes(c.ticker) ? "mentioned" : ""}
            onClick={() => onSelect(c.ticker)}
          >
            <b>{c.ticker}</b>
            <small title="Raw score">
              {proposals.some((p) => p.ticker === c.ticker)
                ? "Proposed"
                : (c.score?.toFixed(1) ?? "")}
            </small>
          </button>
        ))}
        {!list.length && (
          <p className="pm-quiet">
            {query
              ? "No matching securities."
              : source === "candidates"
                ? "This run has not reported candidates yet."
                : source === "watchlist"
                  ? "No watchlist names available."
                  : "The book has no holdings."}
          </p>
        )}
      </div>
      <small className="pm-quiet">
        {source === "watchlist"
          ? "The current watchlist, not a reconstruction of an earlier run."
          : source === "candidates"
            ? "Names this run sent to the PM."
            : "Current holdings."}
      </small>
    </section>
  );
}

export default function PmColumn(props: Props) {
  const {
    pid,
    mode,
    view,
    running,
    waiting,
    loading,
    sealing,
    isComplete,
    isHold,
    fallback,
    fallbackReason,
    failure,
    thinking,
    recordedText,
    recordedLabel,
    narrativeText,
    outputChars,
    typicalCall,
    decision,
    proposals,
    pendingTickers,
    projection,
    showProposed,
    packet,
    packetStatus,
    readyCount,
    attempts,
    traceId,
    book,
    candidates,
    candidateCount,
    watchlist,
    known,
    held,
    mentions,
    beat,
    narrative,
    selected,
    browsing,
    onSelect,
    onCloseCard,
    onBrowse,
    columnRef,
  } = props;
  const body = useRef<HTMLDivElement>(null);
  const beatMark = useRef<HTMLElement>(null);
  const [follow, setFollow] = useState(true);
  const live = running && view === "thinking" && !narrative.viewing;
  const proseText = live
    ? thinking
    : narrative.viewing
      ? narrativeText
      : recordedText || narrativeText;
  const equity = projection.equity;

  // Live output follows the newest text unless the operator scrolled back.
  useEffect(() => {
    if (!live || !follow || selected || browsing) return;
    const frame = requestAnimationFrame(() => {
      const el = body.current;
      if (el) el.scrollTop = el.scrollHeight;
    });
    return () => cancelAnimationFrame(frame);
  }, [thinking, live, follow, selected, browsing]);
  // Paced playback keeps the lit sentence in view, scrolling only this column.
  useEffect(() => {
    if (!narrative.viewing || !beat) return;
    const frame = requestAnimationFrame(() => {
      const el = body.current,
        mark = beatMark.current;
      if (el && mark)
        el.scrollTop = Math.max(0, mark.offsetTop - el.clientHeight / 3);
    });
    return () => cancelAnimationFrame(frame);
  }, [beat, narrative.viewing]);

  const accepted = proposals.filter(
    (p) => p.status === "passed" || p.status === "modified",
  );
  const title = selected
    ? "Security"
    : browsing
      ? "Securities"
      : view === "pending"
        ? waiting
          ? "Starting"
          : sealing
            ? "Finalizing"
            : "Loading"
        : view === "before"
          ? running
            ? "What the PM will receive"
            : "What the PM received"
          : view === "thinking"
            ? narrative.viewing
              ? "Replaying the PM’s thinking"
              : live
                ? "The PM is thinking"
                : "The PM’s thinking"
            : view === "failed"
              ? "Analysis stopped"
              : fallback && isComplete
                ? "PM unavailable"
                : isHold
                  ? "The PM held"
                  : "The PM’s decision";
  let content;
  if (selected)
    content = (
      <TickerCard
        pid={pid}
        ticker={selected}
        proposals={proposals}
        candidates={candidates}
        watchlist={watchlist}
        book={book}
        equity={equity}
        packet={packet}
      />
    );
  else if (browsing)
    content = (
      <SecurityBrowser
        watchlist={watchlist}
        candidates={candidates}
        held={held}
        proposals={proposals}
        mentions={mentions}
        onSelect={onSelect}
      />
    );
  else if (view === "pending")
    content = (
      <p className="pm-quiet">
        {waiting
          ? "Waiting for this run’s first backend event."
          : sealing
            ? "Retrieving this run’s decision and review packet."
            : loading
              ? "Retrieving the book and the latest recorded run."
              : "No recorded analysis. Start Analyze from portfolio commands."}
      </p>
    );
  else if (view === "before")
    content = (
      <>
        <dl className="pm-inputs">
          <div>
            <dt>Book</dt>
            <dd>
              {book ? usd(equity, { compact: true }) : "—"}
              <small>
                {book
                  ? `${held.length} holding${held.length === 1 ? "" : "s"} · ${usd(book.cash, { compact: true })} cash`
                  : "Book unavailable"}
              </small>
            </dd>
          </div>
          <div>
            <dt>Candidate board</dt>
            <dd>
              {candidateCount !== null
                ? num(candidateCount)
                : candidates.length
                  ? num(candidates.length)
                  : "—"}
              <small>
                {candidateCount !== null || candidates.length
                  ? "names sent forward for the PM"
                  : "Not reported yet"}
              </small>
            </dd>
          </div>
          {running && typicalCall && (
            <div>
              <dt>Typical PM call</dt>
              <dd>
                {mss(typicalCall.p25 / 1000)}–{mss(typicalCall.p75 / 1000)}
                <small>{typicalCall.n} past calls · not an ETA</small>
              </dd>
            </div>
          )}
        </dl>
        {candidates.length > 0 && (
          <ol className="pm-board" aria-label="Top candidates">
            {candidates.slice(0, 10).map((c) => (
              <li key={c.ticker}>
                <button type="button" onClick={() => onSelect(c.ticker)}>
                  <b>{c.ticker}</b>
                  <span>{c.sector}</span>
                  <small title="Raw score">{c.score?.toFixed(1) ?? "—"}</small>
                </button>
              </li>
            ))}
          </ol>
        )}
        {candidates.length > 10 && (
          <button
            type="button"
            className="pm-link"
            onClick={() => onBrowse(true)}
          >
            All {num(candidates.length)} candidates
          </button>
        )}
      </>
    );
  else if (view === "thinking" || view === "failed")
    content = (
      <>
        {view === "failed" && (
          <p className="pm-alert" role="alert">
            {failure || "The backend reported that this run failed."}
          </p>
        )}
        {(live || narrative.viewing) && (
          <p className="pm-meta">
            {live && <i className="pm-live-dot" aria-hidden="true" />}
            {narrative.viewing
              ? `Recorded text · paced playback ${narrative.progress}`
              : live
                ? `Provider summary of its reasoning${outputChars ? ` · ${num(outputChars)} characters received` : ""}`
                : recordedLabel}
          </p>
        )}
        {!live && !narrative.viewing && proseText && (
          <p className="pm-meta">{recordedLabel}</p>
        )}
        {proseText ? (
          <PmProse
            text={proseText}
            known={known}
            beat={beat}
            onSelect={onSelect}
            beatRef={beatMark}
          />
        ) : (
          <p className="pm-quiet">
            {running
              ? outputChars
                ? "Response characters are arriving; the provider has not sent summary text."
                : "Waiting for the provider’s first output. Quiet stretches mean nothing new has arrived."
              : "No thinking text was stored for this run."}
          </p>
        )}
        {pendingTickers.length > 0 && (
          <div className="pm-validating" aria-live="polite">
            <b>
              Response received · validating {pendingTickers.length} proposal
              {pendingTickers.length === 1 ? "" : "s"}
            </b>
            <div>
              {pendingTickers.map((p, i) => (
                <button
                  type="button"
                  key={`${p.action}:${p.ticker}:${i}`}
                  onClick={() => onSelect(p.ticker)}
                >
                  {p.action} {p.ticker}
                </button>
              ))}
            </div>
            {decision.thesis && <p>{decision.thesis}</p>}
          </div>
        )}
      </>
    );
  else
    content = (
      <>
        {fallback && isComplete && (
          <p className="pm-alert" role="alert">
            The provider call failed, so the PM wrote no plan this run.
            {fallbackReason ? ` ${fallbackReason}` : ""}
          </p>
        )}
        {decision.thesis ? (
          <p className="pm-thesis">{decision.thesis}</p>
        ) : !fallback ? (
          <p className="pm-quiet">The PM’s written thesis was not stored.</p>
        ) : null}
        {proposals.length > 0 ? (
          <>
            <p className="pm-section-title">
              {proposals.length} trade{proposals.length === 1 ? "" : "s"}{" "}
              proposed · {accepted.length} passed validation
              <small>Share of book at proposal price</small>
            </p>
            <TradeList
              proposals={proposals}
              equity={equity}
              packet={packet}
              onSelect={onSelect}
            />
          </>
        ) : isHold ? (
          <p className="pm-quiet">No trades proposed. The book stays as it is.</p>
        ) : null}
        {decision.notes.length > 0 && (
          <details className="pm-fold" open={decision.notes.length <= 3}>
            <summary>
              What the PM is watching <b>{decision.notes.length}</b>
            </summary>
            <ul className="pm-notes">
              {decision.notes.map((n, i) => (
                <li key={i}>
                  <b>{n.subject}</b>
                  {n.hypothesis && <p>{n.hypothesis}</p>}
                  {n.watch && (
                    <p>
                      <span>Watch</span> {n.watch}
                    </p>
                  )}
                  {n.invalidation && (
                    <p>
                      <span>Wrong if</span> {n.invalidation}
                    </p>
                  )}
                </li>
              ))}
            </ul>
          </details>
        )}
        <details className="pm-fold">
          <summary>
            {showProposed ? "Book after these trades" : "Current book"}{" "}
            <b>{usd(equity, { compact: true })}</b>
          </summary>
          <p className="pm-usage">{projection.reason}</p>
          <div className="pm-book">
            {projection.rows
              .filter((r) => showProposed || r.current > 0 || r.ticker === "CASH")
              .map((r) => (
                <button
                  key={`${pid}:${r.ticker}:book`}
                  type="button"
                  onClick={() => r.ticker !== "CASH" && onSelect(r.ticker)}
                  disabled={r.ticker === "CASH"}
                >
                  <span>{r.ticker}</span>
                  <b>
                    {equity > 0
                      ? `${((100 * r.current) / equity).toFixed(1)}%`
                      : "—"}
                  </b>
                  {showProposed && (
                    <strong
                      className={
                        Math.abs(r.proposed - r.current) > 0.01 ? "changed" : ""
                      }
                    >
                      →{" "}
                      {equity > 0
                        ? `${((100 * r.proposed) / equity).toFixed(1)}%`
                        : "—"}
                    </strong>
                  )}
                </button>
              ))}
          </div>
        </details>
        <details className="pm-fold">
          <summary>How it got there</summary>
          {narrative.available && (
            <button
              type="button"
              className="pm-link"
              onClick={narrative.toggle}
            >
              {narrative.playing
                ? "Pause playback"
                : "▷ Play the thinking through the field"}
            </button>
          )}
          {recordedText ? (
            <>
              <p className="pm-meta">{recordedLabel}</p>
              <PmProse
                text={recordedText}
                known={known}
                beat={null}
                onSelect={onSelect}
              />
            </>
          ) : (
            <p className="pm-quiet">No thinking summary was stored for this run.</p>
          )}
          <Usage attempts={attempts} />
          {traceId && <p className="pm-usage">Trace {traceId}</p>}
        </details>
      </>
    );

  return (
    <aside
      className="df-pm"
      ref={columnRef}
      aria-label="Portfolio manager"
      id={`df-pm-${pid}`}
    >
      <div className="df-pm-head">
        <h2>{title}</h2>
        <div>
          {narrative.viewing && !selected && !browsing && (
            <>
              <button type="button" className="pm-link" onClick={narrative.toggle}>
                {narrative.playing ? "Pause" : "Resume"}
              </button>
              <button type="button" className="pm-link" onClick={narrative.stop}>
                Return to decision
              </button>
            </>
          )}
          {selected || browsing ? (
            <button
              type="button"
              className="pm-link"
              onClick={() => (selected ? onCloseCard() : onBrowse(false))}
            >
              ← Back
            </button>
          ) : (
            <button
              type="button"
              className="pm-link"
              onClick={() => onBrowse(true)}
            >
              Securities
            </button>
          )}
        </div>
      </div>
      <div
        className="df-pm-body"
        ref={body}
        onScroll={(e) => {
          if (!live) return;
          const el = e.currentTarget;
          setFollow(el.scrollHeight - el.scrollTop - el.clientHeight < 60);
        }}
      >
        {content}
      </div>
      <div className="df-pm-foot">
        {live && !follow && !selected && !browsing && (
          <button
            className="pm-link"
            type="button"
            onClick={() => setFollow(true)}
          >
            Follow output ↓
          </button>
        )}
        <span>
          {running
            ? "Analysis in progress · no approval available"
            : waiting
              ? "Waiting for a new run"
              : isComplete
                ? packetStatus
                : view === "failed"
                  ? "Run stopped · the retained evidence stays here"
                  : "Run data pending"}
        </span>
        {packet && isComplete && !running ? (
          <a className="df-review-link" href={to.review(pid, undefined, mode)}>
            {readyCount
              ? `Review and commit ${readyCount} trade${readyCount === 1 ? "" : "s"}`
              : "Open Trade Review"}
          </a>
        ) : !running && !waiting ? (
          <a className="df-secondary-link" href={to.commands(pid)}>
            Portfolio commands
          </a>
        ) : null}
      </div>
    </aside>
  );
}
