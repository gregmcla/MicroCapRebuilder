import {
  useEffect,
  useMemo,
  useRef,
  useState,
  type CSSProperties,
} from "react";
import type { WatchlistCandidate } from "../../lib/types";
import type {
  FieldCandidate,
  FieldPhase,
  FieldProjection,
  FieldProposal,
} from "./fieldModel";
import { num, usd } from "../lib/format";
import MarketDepth from "./MarketDepth";
import { fieldLayout } from "./fieldLayout";
import AttentionLinks from "./AttentionLinks";
import type { AttentionBeat } from "./attentionModel";

interface Props {
  failed?: boolean;
  fallback?: boolean;
  pid: string;
  name: string;
  phase: FieldPhase;
  candidates: FieldCandidate[];
  candidateCount: number | null;
  watchlist?: WatchlistCandidate[];
  watchlistError?: string;
  held: string[];
  proposals: FieldProposal[];
  mentions: string[];
  attention: AttentionBeat | null;
  recentAttention: AttentionBeat[];
  attentionLabel: string;
  narrativePlaying: boolean;
  narrativeViewing: boolean;
  narrativeAvailable: boolean;
  narrativeProgress: string;
  onNarrativeToggle: () => void;
  onNarrativeStop: () => void;
  proposedMentions: { ticker: string; action: string }[];
  selected: string | null;
  onSelect: (ticker: string) => void;
  projection: FieldProjection;
  scrub: number;
  showProposed: boolean;
  universe: number | null;
  universeSource: string;
  scanAt?: string | null;
  survivors: number | null;
  pulse: number;
  emptyLabel: string;
  active: boolean;
  output: string;
}
const titles: Record<FieldPhase, string> = {
  book: "The starting point",
  discovery: "The field narrows",
  pm: "Evidence in motion",
  validation: "Conviction, tested",
  review: "The decision, in full",
};
const ordinals: Record<FieldPhase, string> = {
  book: "01",
  discovery: "02",
  pm: "03",
  validation: "04",
  review: "05",
};
const curve = (x: number, y: number, ex: number, ey: number) =>
  `M ${x} ${y} C ${x + (ex - x) * 0.52} ${y}, ${ex - (ex - x) * 0.28} ${ey}, ${ex} ${ey}`;
const EMPTY_WATCHLIST: WatchlistCandidate[] = [];

export default function FieldScene({
  failed = false,
  fallback = false,
  pid,
  name,
  phase,
  candidates,
  candidateCount,
  watchlist = EMPTY_WATCHLIST,
  watchlistError,
  held,
  proposals,
  mentions,
  attention,
  recentAttention,
  attentionLabel,
  narrativePlaying,
  narrativeViewing,
  narrativeAvailable,
  narrativeProgress,
  onNarrativeToggle,
  onNarrativeStop,
  proposedMentions,
  selected,
  onSelect,
  projection,
  scrub,
  showProposed,
  universe,
  universeSource,
  scanAt,
  survivors,
  pulse,
  emptyLabel,
  active,
  output,
}: Props) {
  const host = useRef<HTMLDivElement>(null);
  const [size, setSize] = useState({ w: 950, h: 500 });
  const [motion, setMotion] = useState(true);
  const [query, setQuery] = useState("");
  const [boardOpen, setBoardOpen] = useState(false);
  const [board, setBoard] = useState<"watchlist" | "candidates">("watchlist");
  useEffect(() => {
    if (!host.current) return;
    const observer = new ResizeObserver(([entry]) =>
      setSize({ w: entry.contentRect.width, h: entry.contentRect.height }),
    );
    observer.observe(host.current);
    return () => observer.disconnect();
  }, []);
  const { w, h } = size;
  const layout = fieldLayout(w, h);
  const { compact: narrow, cx, cy, radius } = layout;
  const tickers = useMemo(() => watchlist.map((c) => c.ticker), [watchlist]);
  const available = [
    ...new Set([...candidates.map((c) => c.ticker), ...tickers]),
  ];
  const count = layout.marketCount;
  // Reserve focus slots for offscreen names; all other anchors keep their rank.
  const priority = available.slice(0, count);
  const important = [
    ...new Set([
      ...mentions.slice(0, 6),
      ...proposedMentions.map((p) => p.ticker),
      ...(selected ? [selected] : []),
    ]),
  ].filter((t) => available.includes(t) || !held.includes(t));
  const missing = important
    .filter((t) => !priority.includes(t))
    .slice(0, narrow ? 4 : 6);
  priority.splice(
    Math.max(0, count - missing.length),
    missing.length,
    ...missing,
  );
  const names = priority.slice(0, count).map((ticker, i) => {
    const col = i % layout.marketColumns,
      row = Math.floor(i / layout.marketColumns),
      rows = Math.ceil(Math.min(count, priority.length) / layout.marketColumns);
    return {
      ticker,
      x: layout.marketX(col),
      y: layout.rowY(row, rows),
    };
  });
  const proposedNames = showProposed
    ? projection.rows
        .filter((r) => r.ticker !== "CASH" && r.current === 0 && r.proposed > 0)
        .map((r) => r.ticker)
    : [];
  const bookNames = [
    ...new Set([
      ...proposedNames,
      ...(narrow
        ? proposals.filter((p) => held.includes(p.ticker)).map((p) => p.ticker)
        : []),
      ...held,
    ]),
  ];
  const visibleBook = bookNames.slice(0, layout.bookCount);
  const missingHeld = [...new Set([...(selected ? [selected] : []), ...mentions])]
    .filter((t) => held.includes(t) && !visibleBook.includes(t))
    .slice(0, layout.bookCount);
  visibleBook.splice(
    Math.max(0, visibleBook.length - missingHeld.length),
    missingHeld.length,
    ...missingHeld,
  );
  const holdings = visibleBook.map((ticker, i) => ({
    ticker,
    x: layout.bookX,
    y: layout.rowY(i, visibleBook.length),
  }));
  const rowValue = (ticker: string) =>
    projection.rows.find((r) => r.ticker === ticker);
  const list = (board === "watchlist" ? watchlist : candidates).filter((c) =>
    `${c.ticker} ${c.sector}`.toLowerCase().includes(query.toLowerCase()),
  );
  const accepted = proposals.filter(
    (p) => p.status === "passed" || p.status === "modified",
  );
  const rejected = proposals.filter((p) => p.status === "rejected");
  const phaseTitle = titles[phase];
  const anchors = [
    ...names.map((n) => ({ ...n, side: "market" as const })),
    ...holdings.map((n) => ({ ...n, x: n.x - (narrow ? 30 : 45), side: "book" as const })),
  ];
  const focusKey = anchors
    .filter((a) => mentions.slice(0, 6).includes(a.ticker))
    .map(
      (a) =>
        `${((a.x - cx) / radius).toFixed(3)},${((a.y - cy) / radius).toFixed(3)}`,
    )
    .join(";");

  return (
    <>
      <div
        className={`df-scene df-spatial ${motion ? "" : "motion-paused"} ${narrow ? "compact-scene" : ""} phase-${phase} ${active ? "active-run" : ""} ${attention ? "has-attention" : ""}`}
        ref={host}
        aria-label="Decision field"
      >
        <div className="df-chapter-mark" aria-hidden="true">
          <span>{ordinals[phase]}</span><i />
        </div>
        <MarketDepth
          width={w}
          height={h}
          universe={universe}
          tickers={tickers}
          phase={phase}
          motion={motion}
          pulse={pulse}
          focusKey={focusKey}
          attentionPulse={attention?.id ?? 0}
        />
        <div className="df-spatial-top">
          <div>
            <span className="df-eyebrow">Market / Discovery</span>
            <strong>
              {universe === null ? "Universe" : num(universe)}
              <small>
                {universe === null
                  ? "Awaiting universe count"
                  : "securities in universe"}
              </small>
            </strong>
            <span>
              {universeSource}
              {scanAt && universeSource === "Latest scan"
                ? ` · ${new Date(scanAt).toLocaleDateString([], { month: "short", day: "numeric" })}`
                : ""}
              {survivors !== null ? ` · ${num(survivors)} prefiltered` : ""}
            </span>
          </div>
          <div className="df-spatial-book-title">
            <span className="df-eyebrow">Portfolio / Book</span>
            <strong>{usd(projection.equity, { compact: true })}</strong>
            <span>Current book · {held.length} holdings</span>
          </div>
        </div>
        <svg
          className="df-spatial-links"
          width={w}
          height={h}
          viewBox={`0 0 ${w} ${h}`}
          aria-hidden="true"
        >
          <defs>
            <linearGradient id={`df-flow-${pid}`}>
              <stop stopColor="var(--signal)" stopOpacity=".02" />
              <stop offset=".75" stopColor="var(--signal)" stopOpacity=".6" />
              <stop offset="1" stopColor="var(--signal-strong)" />
            </linearGradient>
            <linearGradient id={`df-beam-${pid}`} x1="0" y1="0" x2="1" y2="0">
              <stop stopColor="var(--signal)" stopOpacity="0" />
              <stop offset=".5" stopColor="var(--signal)" stopOpacity=".22" />
              <stop offset="1" stopColor="var(--signal)" stopOpacity="0" />
            </linearGradient>
          </defs>
          {candidates.length > 0 &&
            names
              .filter((n) => candidates.some((c) => c.ticker === n.ticker))
              .map((n) => (
                <path
                  key={`${n.ticker}:candidate`}
                  d={curve(n.x + 20, n.y, cx - radius, cy)}
                  stroke={`url(#df-flow-${pid})`}
                  className="df-context-thread"
                />
              ))}
          <AttentionLinks
            pid={pid}
            beat={attention}
            recent={recentAttention}
            anchors={anchors}
            cx={cx}
            cy={cy}
            radius={radius}
          />
          {holdings.map((n) => {
            const p = proposals.find((p) => p.ticker === n.ticker);
            return (
              <path
                key={`${pid}:${n.ticker}:held`}
                d={curve(cx + radius * 0.8, cy, n.x - (narrow ? 30 : 45), n.y)}
                className={`df-holding-thread ${!attention && n.ticker === selected ? "selected" : ""} ${p?.status ?? ""}`}
              />
            );
          })}
          <line
            x1={w * 0.755}
            x2={w * 0.755}
            y1={layout.top - 10}
            y2={layout.bottom + 10}
            className={`df-boundary ${phase === "validation" || phase === "review" ? "active" : ""}`}
          />
          <text
            x={w * 0.755}
            y={h - 78}
            textAnchor="middle"
            className="df-svg-label"
          >
            GATES
          </text>
          {proposals.map((p, i) => {
            const dest = holdings.find((n) => n.ticker === p.ticker);
            const blocked =
              p.status === "rejected" || p.status === "unverified";
            const ey = dest?.y ?? layout.rowY(i, proposals.length);
            const ex = blocked ? w * 0.755 : w * 0.825;
            return (
              <g
                className={`df-proposal-path ${p.status}`}
                key={`${pid}:${p.id}`}
              >
                <path
                  d={curve(cx + radius * 0.78, cy, ex, ey)}
                  pathLength="1"
                />
                {blocked && (
                  <text
                    x={ex}
                    y={ey + 5}
                    textAnchor="middle"
                    className="df-stop-mark"
                  >
                    {p.status === "rejected" ? "×" : "?"}
                  </text>
                )}
                {!dest && (
                  <text x={ex + 12} y={ey + 4} className="df-svg-ticker">
                    {p.ticker}
                  </text>
                )}
              </g>
            );
          })}
        </svg>
        <div
          className="df-core-caption"
          style={{ left: cx, top: cy, width: radius * 1.55, "--core-type": `${Math.min(42, radius * 0.38)}px` } as CSSProperties}
        >
          <span>{attention ? `${name} / PM focus` : "Decision engine"}</span>
          <strong
            key={attention?.tickers[0] ?? name}
            className={attention ? "df-focus-symbol" : ""}
          >
            {attention?.tickers[0] ?? (name.length > 12 ? "MCR" : name)}
          </strong>
          <em>
            {attention
              ? `${mentions.length} name${mentions.length === 1 ? "" : "s"} mentioned`
              : ordinals[phase]}{" "}
            /{" "}
            {failed
              ? "Stopped"
              : phase === "pm"
              ? "Deliberation"
              : phase === "review"
                ? "Recorded"
                : phase}
          </em>
        </div>
        <div
          className="df-core-title"
          style={{ left: cx, top: h - 80, width: narrow ? w * 0.46 : w * 0.36 }}
          key={phase}
        >
          <span>
            {ordinals[phase]} / {phase === "pm" ? "Portfolio manager" : "Decision formation"}
          </span>
          <strong>
            {failed
              ? "Analysis stopped"
              : attention
              ? "Following the evidence"
              : fallback
                ? "PM unavailable"
                : phaseTitle}
          </strong>
          <small>
            {failed
              ? "Inspect the retained run evidence"
              : attention
              ? attentionLabel
              : fallback
                ? "Provider failure · protective-sell fallback only"
                : phase === "review" && proposals.length
                  ? `${accepted.length} validated · ${rejected.length} rejected`
                  : phase === "pm"
                    ? "Provider output drives evidence paths"
                    : candidateCount !== null
                      ? `${candidateCount} candidates reported in this run`
                      : "Candidate board not yet reported"}
          </small>
        </div>
        {names.map((n) => {
          const scored = candidates.find((c) => c.ticker === n.ticker);
          const watched = watchlist.find((c) => c.ticker === n.ticker);
          return (
            <button
              type="button"
              key={`${pid}:${n.ticker}:market`}
              className={`df-market-name ${n.ticker === selected ? "selected" : ""} ${mentions.includes(n.ticker) ? "mentioned" : ""}`}
              style={{ left: n.x, top: n.y }}
              onClick={() => onSelect(n.ticker)}
              aria-label={`Inspect ${n.ticker}${scored ? ", run candidate" : watched ? ", current watchlist" : ", proposed security"}`}
              aria-pressed={n.ticker === selected}
            >
              <i />
              <b>{n.ticker}</b>
              <small>
                {scored?.score?.toFixed(1) ?? watched?.score.toFixed(1) ?? "—"}
              </small>
            </button>
          );
        })}
        {!names.length && (
          <span className="df-spatial-empty">
            {watchlistError ?? emptyLabel}
          </span>
        )}
        {holdings.map((n) => {
          const row = rowValue(n.ticker);
          const weight =
            row && projection.equity
              ? (row.current / projection.equity) * 100
              : 0;
          const next =
            row && projection.equity
              ? ((row.current + ((row.proposed - row.current) * scrub) / 100) /
                  projection.equity) *
                100
              : weight;
          const p = proposals.find((p) => p.ticker === n.ticker);
          return (
            <button
              type="button"
              key={`${pid}:${n.ticker}:book`}
              className={`df-holding-name ${proposedNames.includes(n.ticker) ? "is-proposed" : ""} ${selected === n.ticker ? "selected" : ""} ${p?.status ?? ""} ${mentions.includes(n.ticker) ? "mentioned" : ""}`}
              style={
                {
                  left: n.x,
                  top: n.y,
                  "--weight": `${Math.min(100, weight * 3)}%`,
                  "--next-weight": `${Math.min(100, next * 3)}%`,
                } as CSSProperties
              }
              onClick={() => onSelect(n.ticker)}
              aria-label={`Inspect ${proposedNames.includes(n.ticker) ? "proposed" : "holding"} ${n.ticker}, ${(showProposed ? next : weight).toFixed(1)} percent`}
            >
              <span>
                <b>
                  {n.ticker}
                  {proposedNames.includes(n.ticker) && <sup>PLAN</sup>}
                </b>
                <small>
                  {showProposed ? next.toFixed(1) : weight.toFixed(1)}%
                </small>
              </span>
              <i />
              {showProposed && <em />}
            </button>
          );
        })}
        {proposedMentions.length > 0 && (
          <div
            className="df-proposal-reveal"
            key={proposedMentions.map((p) => p.ticker).join()}
          >
            <span>PM proposals · awaiting validation</span>
            <div>
              {proposedMentions.map((p, i) => (
                <button
                  type="button"
                  key={`${p.action}:${p.ticker}:${i}`}
                  onClick={() => onSelect(p.ticker)}
                >
                  <small>{p.action}</small>
                  <b>{p.ticker}</b>
                </button>
              ))}
            </div>
          </div>
        )}
        <div className="df-spatial-bottom">
          <span>
            {watchlist.length} watchlist names · {names.length} foreground
            {bookNames.length > holdings.length
              ? ` · +${bookNames.length - holdings.length} names in Book`
              : ""}
          </span>
          <button
            type="button"
            aria-pressed={motion}
            onClick={() => setMotion(!motion)}
          >
            {motion ? "Ⅱ Pause" : "▷ Resume"} spatial motion
          </button>
        </div>
      </div>
      <section
        className={`df-attention-stage ${attention ? "is-speaking" : ""}`}
        aria-label="PM attention"
      >
        <div className="df-attention-toolbar">
          <span>
            <i />
            {failed
              ? "Inspect the retained run evidence"
              : attention
              ? attentionLabel
              : output
                ? "PM narrative"
                : "Run signal"}
          </span>
          <div>
            {narrativeAvailable && (
              <button type="button" onClick={onNarrativeToggle}>
                {narrativePlaying
                  ? "Ⅱ Pause narrative"
                  : narrativeViewing
                    ? "▷ Resume narrative"
                    : "▷ Play PM narrative"}
              </button>
            )}
            {narrativeViewing && (
              <button type="button" onClick={onNarrativeStop}>
                Return to decision
              </button>
            )}
            <small>{narrativeProgress}</small>
          </div>
        </div>
        {attention ? (
          <div className="df-attention-sentence" key={attention.id}>
            <div className="df-mentioned-chips">
              {attention.tickers.map((t) => (
                <button type="button" key={t} onClick={() => onSelect(t)}>
                  <i />
                  {t}
                  <small>
                    {held.includes(t)
                      ? "HELD"
                      : watchlist.some((c) => c.ticker === t)
                        ? "WATCHLIST"
                        : "CANDIDATE"}
                  </small>
                </button>
              ))}
            </div>
            <blockquote>
              {attention.text
                .split(/(\$?\b[A-Z][A-Z0-9]*(?:[.-][A-Z0-9]+)*\b)/g)
                .map((part, i) =>
                  attention.tickers.includes(part.replace(/^\$/, "")) ? (
                    <mark key={i}>{part}</mark>
                  ) : (
                    part
                  ),
                )}
            </blockquote>
          </div>
        ) : (
          <p className="df-narrative-idle">
            {fallback && !output
              ? "The PM call failed without a stored transcript. See the recorded failure above."
              : phase === "pm"
                ? "Listening for the next PM mention…"
                : output
                  ? "Play the PM narrative to follow the securities discussed in the recorded output."
                  : "The book, market context and candidate board form the inputs to this decision."}
          </p>
        )}
        {recentAttention.length > 0 && (
          <div className="df-attention-history">
            <span>Earlier mentions</span>
            {recentAttention.slice(-3).map((b) => (
              <span key={b.id}>{b.tickers.join(" · ")}</span>
            ))}
          </div>
        )}
      </section>
      <section className="df-market-board" aria-label="Market securities">
        <button type="button" className="df-board-disclosure" aria-expanded={boardOpen} aria-controls={`df-board-${pid}`} onClick={() => setBoardOpen(!boardOpen)}>
          <span>Explore securities <b>{watchlist.length} watchlist · {candidates.length} run candidates</b></span>
          <span>{boardOpen ? "Close −" : "Browse +"}</span>
        </button>
        <div id={`df-board-${pid}`} hidden={!boardOpen}>
          <div className="df-board-toolbar">
            <div role="group" aria-label="Security source">
              <button
                type="button"
                aria-pressed={board === "watchlist"}
                onClick={() => setBoard("watchlist")}
              >
                Watchlist <b>{watchlist.length}</b>
              </button>
              <button
                type="button"
                aria-pressed={board === "candidates"}
                onClick={() => setBoard("candidates")}
              >
                Run candidates <b>{candidates.length}</b>
              </button>
            </div>
            <input
              type="search"
              value={query}
              onChange={(e) => setQuery(e.target.value)}
              placeholder="Find ticker or sector"
              aria-label="Search market securities"
            />
          </div>
          <div className="df-board-names">
            {list.map((c, i) => (
              <button
                type="button"
                key={`${pid}:${c.ticker}:board`}
                className={mentions.includes(c.ticker) ? "mentioned" : ""}
                aria-pressed={selected === c.ticker}
                onClick={() => onSelect(c.ticker)}
                title={`${c.ticker} · ${c.sector} · ${board === "watchlist" ? "Current watchlist" : "This run"}`}
              >
                <span>{String(i + 1).padStart(2, "0")}</span>
                <b>{c.ticker}</b>
                <small>{c.score?.toFixed(1) ?? "—"}</small>
              </button>
            ))}
            {!list.length && (
              <p>
                {query
                  ? "No matching securities."
                  : board === "watchlist"
                    ? (watchlistError ?? "No watchlist names available.")
                    : "This run reported no candidates. The current watchlist remains available in its own view."}
              </p>
            )}
          </div>
          <div className="df-board-caption">
            {board === "watchlist"
              ? "Current watchlist context · not a reconstruction of an earlier run"
              : "Candidate names reported by this run"}
            <span>
              Universe points show scale · spatial positions are not correlations
            </span>
          </div>
        </div>
      </section>
    </>
  );
}
