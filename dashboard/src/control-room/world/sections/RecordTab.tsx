// Record tab: performance, then everything that happened on this desk on one line of time.
import { useQuery } from "@tanstack/react-query";
import { useMemo, useRef, useState, type MouseEvent as RMouseEvent } from "react";
import type { ClosedTrade, Snapshot, Transaction } from "../../../lib/types";
import { crApi } from "../../lib/api";
import { pct, usd } from "../../lib/format";
import { useDecisionTrace, useDecisionsRecent, useDeskState, useJournal, usePerformance, useSnapshotHistory, useTradeReviews } from "../../lib/hooks";
import { sliceByRange } from "../../lib/range";
import { vsBenchmarkLabel } from "../../lib/vsBenchmark";
import { decisionCounts, decisionCountsText, summaryEntries } from "../../lib/decisionCounts";
import { journalHtml } from "../../lib/journalHtml";
import { traceTimestamp } from "../../intelligence/derive";
import { to } from "../../router";
import { SourceError, Stat } from "./common";
import { cleanMoneyText, clock, shortDate, titleWords } from "./text";

type Kind = "all" | "dec" | "trade" | "closed" | "journal" | "sys" | "warn";
type Outcome = "all" | "gain" | "loss" | "a" | "m" | "v";
type Rng = "1M" | "3M" | "6M" | "1Y" | "ALL";
const KINDS: [Kind, string][] = [
  ["all", "All"],
  ["dec", "PM Decisions"],
  ["trade", "Trades"],
  ["closed", "Round Trips"],
  ["journal", "Journal"],
  ["sys", "System"],
  ["warn", "Warnings"],
];
const STEP_NAMES: Record<string, string> = {
  regime_detection: "Regime Reading",
  market_view: "Trend And Risk Weather",
  layer1_risk: "Checking Stops",
  watchlist_scoring: "Scoring",
  ai_allocator_prompt: "Building The Brief",
  ai_allocator_call: "PM Deciding",
  ai_allocator_parse: "Reading The Plan",
  ai_allocator_validate: "Validator",
  result_assemble: "Assembling The Plan",
};
const stepLabel = (n: string) => STEP_NAMES[n] ?? titleWords(n);
const duration = (ms: number | null | undefined) => (ms == null ? "" : ms < 1000 ? `${Math.round(ms)} Ms` : ms < 60000 ? `${(ms / 1000).toFixed(1)} Sec` : `${(ms / 60000).toFixed(1)} Min`);
const stampOf = (t: string | null | undefined) => String(t ?? "").replace(" ", "T").slice(0, 16);

interface Ev {
  id: string;
  ty: Exclude<Kind, "all">;
  ts: string;
  head: string;
  text: string;
  sub: string;
  subTone?: string;
  ticks: string[];
  counts?: { a: number; m: number; v: number };
  gain?: boolean;
  traceId?: string;
  trade?: ClosedTrade;
  journal?: string;
}

function EquityCurve({ points, hue, day, onDay, decisionDays, loading = false }: { points: Snapshot[]; hue: string; day: string | null; onDay(d: string | null): void; decisionDays: Set<string>; loading?: boolean }) {
  const box = useRef<HTMLDivElement>(null);
  const [hover, setHover] = useState<{ i: number; u: number } | null>(null);
  if (points.length < 2) return <p className="lm-empty">{loading ? "Reading the history…" : "No multi-session history exists for this range."}</p>;
  const v = points.map((p) => p.total_equity);
  const lo = Math.min(...v);
  const hi = Math.max(...v);
  const rg = hi - lo || 1;
  const W = 1000;
  const H = 230;
  const HB = 46;
  const X = (i: number) => (i / (points.length - 1)) * W;
  const Y = (y: number) => H - 8 - ((y - lo) / rg) * (H - 22);
  const line = v.map((y, i) => `${X(i).toFixed(1)},${Y(y).toFixed(1)}`).join(" ");
  const dm = Math.max(...points.map((p) => Math.abs(p.day_pnl ?? 0)), 1);
  const bw = Math.max((W / points.length) * 0.62, 1.2);
  const at = (e: RMouseEvent<HTMLDivElement>) => {
    const r = box.current!.getBoundingClientRect();
    const u = Math.max(0, Math.min(1, (e.clientX - r.left) / r.width));
    return { u, i: Math.round(u * (points.length - 1)) };
  };
  const sel = day ? points.findIndex((p) => p.date === day) : -1;
  const shown = hover ? points[hover.i] : null;
  const cross = hover ? hover.i : sel;
  return (
    <div
      ref={box}
      className="lm-rc"
      onPointerMove={(e) => setHover(at(e))}
      onPointerLeave={() => setHover(null)}
      onClick={(e) => {
        const d = points[at(e).i].date;
        onDay(day === d ? null : d);
      }}
    >
      <svg viewBox={`0 0 ${W} ${H}`} preserveAspectRatio="none" style={{ height: 230 }} role="img" aria-label="Equity curve">
        <polygon points={`0,${H} ${line} ${W},${H}`} fill={hue} opacity=".09" />
        {points.map((p, i) => (decisionDays.has(p.date) ? <line key={p.date} x1={X(i)} x2={X(i)} y1={Y(p.total_equity)} y2={H} stroke={hue} strokeOpacity=".34" vectorEffect="non-scaling-stroke" /> : null))}
        <polyline points={line} fill="none" stroke={hue} strokeWidth="1.8" vectorEffect="non-scaling-stroke" />
      </svg>
      <svg viewBox={`0 0 ${W} ${HB}`} preserveAspectRatio="none" style={{ height: 46 }} aria-hidden="true">
        {points.map((p, i) => {
          const d = p.day_pnl ?? 0;
          const h = (Math.abs(d) / dm) * (HB / 2 - 2);
          return <rect key={p.date} x={X(i) - bw / 2} y={d >= 0 ? HB / 2 - h : HB / 2} width={bw} height={h} fill={d >= 0 ? "#7fe3b4" : "#ff9a92"} opacity=".75" />;
        })}
      </svg>
      <i className="lm-rcx" style={cross >= 0 ? { left: `${(cross / (points.length - 1)) * 100}%`, opacity: 1 } : undefined} />
      {shown && hover ? (
        <div className="lm-rct" style={{ left: `${Math.max(9, Math.min(91, hover.u * 100))}%`, opacity: 1 }}>
          <b>{shortDate(shown.date)}</b> {usd(shown.total_equity)} <span className={(shown.day_pnl ?? 0) >= 0 ? "pos" : "neg"}>{usd(shown.day_pnl ?? 0, { sign: true })}</span>
        </div>
      ) : null}
      <div className="lm-cvl">
        <span>{shortDate(points[0].date)}</span>
        <span>
          High {usd(hi)}, Low {usd(lo)}. Hover For A Day, Click To See What Happened.
        </span>
        <span>{shortDate(points[points.length - 1].date)}</span>
      </div>
    </div>
  );
}

function TraceDetail({ pid, id }: { pid: string; id: string }) {
  const t = useDecisionTrace(pid, id);
  if (t.isError) return <SourceError title="This Decision Trace Is Unavailable" error={t.error} onRetry={() => t.refetch()} />;
  if (t.isLoading || !t.data) return <p className="lm-empty">Reading the decision trace…</p>;
  const steps = t.data.steps ?? [];
  const tx = t.data.execute_step?.transactions_written ?? [];
  const drops = t.data.execute_step?.drops ?? [];
  return (
    <div className="lm-recb">
      <div className="lm-stats">
        {summaryEntries(t.data.final_summary).map(([label, value]) => (
          <Stat key={label} value={value} label={label} />
        ))}
      </div>
      <h3>Steps</h3>
      {steps.map((s, i) => (
        <div key={`${s.step_name ?? s.name}:${i}`} className="lm-ro">
          <span>{stepLabel(s.step_name ?? s.name ?? "Unnamed Step")}</span>
          <b className={s.error ? "neg" : undefined}>{s.error ? String(s.error) : duration(s.duration_ms)}</b>
        </div>
      ))}
      <h3>What Executed</h3>
      {t.data.execute_step ? (
        <>
          {tx.length ? (
            tx.map((x) => (
              <a key={x.transaction_id ?? x.proposal_id} className="lm-ro lm-rowlink" href={to.position(pid, x.ticker)}>
                <span>
                  {x.action === "BUY" ? "Bought" : "Sold"} {x.shares.toLocaleString("en-US")} {x.ticker}
                </span>
                <b>{usd(x.price, { cents: true })}</b>
              </a>
            ))
          ) : (
            <p className="lm-empty">Nothing was written.</p>
          )}
          {drops.length ? <p className="lm-lead">{drops.length} {drops.length === 1 ? "proposal was" : "proposals were"} dropped during execution checks.</p> : null}
        </>
      ) : (
        <p className="lm-empty">This run has no execution step attached.</p>
      )}
    </div>
  );
}

function ClosedDetail({ t }: { t: ClosedTrade }) {
  return (
    <div className="lm-recb">
      {t.summary ? <p>{t.summary}</p> : null}
      {t.entry_ai_reasoning ? <p><b>At Entry</b> {t.entry_ai_reasoning}</p> : null}
      {t.exit_ai_reasoning ? <p><b>At Exit</b> {t.exit_ai_reasoning}</p> : null}
      {t.what_worked ? <p><b>Worked</b> {t.what_worked}</p> : null}
      {t.what_failed ? <p><b>Failed</b> {t.what_failed}</p> : null}
      {t.recommendation ? <p><b>Recommendation</b> {t.recommendation}</p> : null}
    </div>
  );
}

export default function RecordTab({ pid, hue, initialTrace, initialTicker }: { pid: string; hue: string; initialTrace?: string | null; initialTicker?: string | null }) {
  const stateQ = useDeskState(pid);
  const history = useSnapshotHistory(pid);
  const perf = usePerformance(pid);
  const reviews = useTradeReviews(pid);
  const decisions = useDecisionsRecent(pid);
  const journal = useJournal(pid);
  const events = useQuery({ queryKey: ["cr", "events", 240], queryFn: () => crApi.systemEvents(undefined, 240), staleTime: 60000, meta: { silentError: true } });
  const [rng, setRng] = useState<Rng>("3M");
  const [kind, setKind] = useState<Kind>("all");
  const [ticker, setTicker] = useState(initialTicker ?? "");
  const [outcome, setOutcome] = useState<Outcome>("all");
  const [dateWin, setDateWin] = useState<"all" | "30" | "90">("all");
  const [day, setDay] = useState<string | null>(null);
  const [open, setOpen] = useState<string | null>(initialTrace ? `t:${initialTrace}` : null);
  const [show, setShow] = useState(60);

  const state = stateQ.data;
  // /state keeps only the last 30 sessions, which made 3M, 6M and All the same chart; the range reads the whole history.
  const rows = history.data ?? state?.snapshots;
  const all = useMemo(() => [...(rows ?? [])].sort((a, b) => a.date.localeCompare(b.date)), [rows]);
  const points = useMemo(() => sliceByRange(all, rng), [all, rng]);
  const peak = all.length ? Math.max(...all.map((s) => s.total_equity)) : null;
  const m = perf.data?.metrics;

  const evs = useMemo<Ev[]>(() => {
    const E: Ev[] = [];
    (decisions.data ?? []).forEach((d) => {
      const { approved: a, modified: mod, vetoed: v } = decisionCounts(d);
      E.push({
        id: `t:${d.trace_id}`,
        ty: "dec",
        ts: stampOf(traceTimestamp(d)),
        head: "PM Decision",
        text: `${titleWords(d.mode ?? "")} run, ${decisionCountsText({ approved: a, modified: mod, vetoed: v })}.`,
        sub: v == null ? `${a} approved` : `${a} approved, ${v} rejected`,
        ticks: d.tickers ?? [],
        counts: { a, m: mod ?? 0, v: v ?? 0 },
        traceId: d.trace_id,
      });
    });
    ((state?.transactions ?? []) as Transaction[]).forEach((x) => {
      const buy = x.action === "BUY";
      E.push({
        id: `x:${x.transaction_id}`,
        ty: "trade",
        ts: stampOf(x.date),
        head: buy ? "Bought" : "Sold",
        text: `${buy ? "Bought" : "Sold"} ${x.shares.toLocaleString("en-US")} ${x.ticker} at ${usd(x.price, { cents: true })}${x.reason ? `, ${titleWords(x.reason)}` : ""}.`,
        sub: usd(x.total_value),
        ticks: [x.ticker],
      });
    });
    (reviews.data?.trades ?? []).forEach((t) => {
      const good = (t.pnl ?? 0) >= 0;
      E.push({
        id: `c:${t.trade_id}`,
        ty: "closed",
        ts: stampOf(t.exit_date),
        head: "Round Trip",
        text: `${t.ticker}, held ${t.holding_days} days${t.entry_price != null && t.exit_price != null ? `, from ${usd(t.entry_price, { cents: true })} to ${usd(t.exit_price, { cents: true })}` : ""}.`,
        sub: t.pnl == null ? "" : `${usd(t.pnl, { sign: true })}${t.pnl_pct == null ? "" : `, ${pct(t.pnl_pct)}`}`,
        subTone: good ? "pos" : "neg",
        ticks: [t.ticker],
        gain: good,
        trade: t,
      });
    });
    (journal.data?.versions ?? []).forEach((j, i) => {
      const v = j as Record<string, unknown>;
      const c = [v.content, v.draft, v.journal, v.text].find((x) => typeof x === "string" && x.trim()) as string | undefined;
      if (!c) return;
      const ts = (v.ts ?? v.timestamp) as string | undefined;
      const first = c.replace(/[#>*`]/g, "").split("\n").map((l) => l.trim()).find((l) => l.length > 30 && !l.startsWith("[") && !l.startsWith("<"));
      E.push({ id: `j:${i}`, ty: "journal", ts: stampOf(ts), head: "Journal", text: (first ?? "Journal entry.").slice(0, 170), sub: "", ticks: [], journal: c });
    });
    (events.data ?? []).forEach((e, i) => {
      if (e.kind === "ANALYZE" || e.kind === "EXECUTE") return;
      if (e.portfolio_id && e.portfolio_id !== pid) return;
      const bad = e.level === "warn" || e.level === "fault";
      E.push({
        id: `e:${e.ts}:${i}`,
        ty: bad ? "warn" : "sys",
        ts: stampOf(e.ts),
        head: e.kind === "MAINT" ? "Maintenance" : titleWords(e.kind),
        text: e.text.replace(/ · /g, ", ").replace(/^(MAINT|SCAN|BOOKS),?\s*/, "").replace(/^./, (c) => c.toUpperCase()),
        sub: "",
        ticks: [],
      });
    });
    return E.sort((a, b) => b.ts.localeCompare(a.ts));
  }, [decisions.data, state?.transactions, reviews.data?.trades, journal.data?.versions, events.data, pid]);

  const decisionDays = useMemo(() => new Set(evs.filter((e) => e.ty === "dec").map((e) => e.ts.slice(0, 10))), [evs]);

  const shown = useMemo(() => {
    let L = evs;
    if (kind !== "all") L = L.filter((e) => e.ty === kind);
    const q = ticker.toUpperCase().trim();
    if (q) L = L.filter((e) => e.ticks.some((t) => t.toUpperCase().includes(q)));
    if (day) L = L.filter((e) => e.ts.slice(0, 10) === day);
    if (outcome === "gain" || outcome === "loss") L = L.filter((e) => e.ty === "closed" && (outcome === "gain" ? e.gain : !e.gain));
    if (outcome === "a" || outcome === "m" || outcome === "v") L = L.filter((e) => e.ty === "dec" && (e.counts?.[outcome] ?? 0) > 0);
    if (dateWin !== "all" && evs.length) {
      const last = new Date(`${evs[0].ts.slice(0, 10)}T12:00:00`);
      last.setDate(last.getDate() - Number(dateWin));
      const cut = last.toISOString().slice(0, 10);
      L = L.filter((e) => e.ts.slice(0, 10) >= cut);
    }
    return L;
  }, [evs, kind, ticker, day, outcome, dateWin]);

  // A list for a kind is only "empty" once the source behind that kind has answered.
  const loadingBy: Record<Exclude<Kind, "all">, boolean> = {
    dec: decisions.isLoading,
    trade: stateQ.isLoading,
    closed: reviews.isLoading,
    journal: journal.isLoading,
    sys: events.isLoading,
    warn: events.isLoading,
  };
  const readingMore = kind === "all" ? Object.values(loadingBy).some(Boolean) : loadingBy[kind];

  const start = state?.starting_capital ?? all[0]?.total_equity;
  return (
    <section className="lm-sec">
      <h2>Record</h2>
      {stateQ.isError ? <SourceError title="Desk History Unavailable" error={stateQ.error} onRetry={() => stateQ.refetch()} /> : null}
      <div className="lm-stats">
        {start != null ? <Stat value={usd(start)} label="Starting Capital" /> : null}
        {peak != null ? <Stat value={usd(peak)} label="Peak Equity" /> : null}
        <Stat value={m?.total_return_pct == null ? "—" : pct(m.total_return_pct)} label="Total Return" tone={m?.total_return_pct == null ? undefined : m.total_return_pct >= 0 ? "pos" : "neg"} />
        <Stat value={m?.alpha_pct == null ? "—" : pct(m.alpha_pct)} label={vsBenchmarkLabel(m, "title")} tone={m?.alpha_pct == null ? undefined : m.alpha_pct >= 0 ? "pos" : "neg"} />
        <Stat value={m?.sharpe_ratio == null ? "—" : m.sharpe_ratio.toFixed(2)} label="Sharpe" />
        <Stat value={m?.max_drawdown_pct == null ? "—" : pct(m.max_drawdown_pct)} label="Max Drawdown" />
        <Stat value={m?.benchmark_return_pct == null ? "—" : pct(m.benchmark_return_pct)} label="Benchmark" />
      </div>
      <div className="lm-seg" style={{ marginBottom: 10 }}>
        {(["1M", "3M", "6M", "1Y", "ALL"] as Rng[]).map((r) => (
          <button key={r} type="button" aria-current={rng === r} onClick={() => setRng(r)}>
            {r === "ALL" ? "All" : r}
          </button>
        ))}
      </div>
      <EquityCurve points={points} hue={hue} day={day} onDay={setDay} decisionDays={decisionDays} loading={stateQ.isLoading || history.isLoading} />
      {perf.isError ? (
        <SourceError title="Analytics Unavailable, Desk History Stays Live" error={perf.error} onRetry={() => perf.refetch()} />
      ) : perf.data?.attribution?.narrative ? (
        <p className="lm-quote" style={{ marginTop: 12 }}>
          <b>Today</b> {cleanMoneyText(perf.data.attribution.narrative)}
        </p>
      ) : null}

      <div className="lm-fline" style={{ marginTop: 16 }}>
        <div className="lm-seg">
          {KINDS.map(([k, l]) => (
            <button
              key={k}
              type="button"
              aria-current={kind === k}
              onClick={() => {
                setKind(k);
                setOpen(null);
                setShow(60);
              }}
            >
              {l}
            </button>
          ))}
        </div>
        <input className="lm-input" style={{ maxWidth: 110 }} placeholder="Ticker" aria-label="Filter by ticker" autoComplete="off" value={ticker} onChange={(e) => { setTicker(e.target.value); setOpen(null); }} />
        <select className="lm-input" aria-label="Filter by outcome" value={outcome} onChange={(e) => setOutcome(e.target.value as Outcome)}>
          <option value="all">All Outcomes</option>
          <option value="gain">Gain</option>
          <option value="loss">Loss</option>
          <option value="a">Approved</option>
          <option value="m">Trimmed</option>
          <option value="v">Rejected</option>
        </select>
        <select className="lm-input" aria-label="Filter by date" value={dateWin} onChange={(e) => setDateWin(e.target.value as "all" | "30" | "90")}>
          <option value="all">All Dates</option>
          <option value="30">Last 30 Days</option>
          <option value="90">Last 90 Days</option>
        </select>
      </div>
      {day ? (
        <p className="lm-lead">
          Showing {shortDate(day)}.{" "}
          <button type="button" className="lm-lnk" onClick={() => setDay(null)}>
            Show All Days
          </button>
        </p>
      ) : null}
      {decisions.isError ? <SourceError title="Decision Traces Unavailable" error={decisions.error} onRetry={() => decisions.refetch()} /> : null}
      {reviews.isError ? <SourceError title="Completed Trades Unavailable" error={reviews.error} onRetry={() => reviews.refetch()} /> : null}
      {shown.length ? (
        <>
          {shown.slice(0, show).map((e) => {
            const canOpen = !!(e.traceId || e.trade || e.journal);
            const isOpen = open === e.id;
            return (
              <div key={e.id} className={`lm-recw ${e.ty === "warn" ? "w" : ""}`}>
                <button type="button" className="lm-rech" disabled={!canOpen} aria-expanded={canOpen ? isOpen : undefined} onClick={() => setOpen(isOpen ? null : e.id)}>
                  <span className="rt">
                    {shortDate(e.ts)}
                    {clock(e.ts) ? `, ${clock(e.ts)}` : ""}
                  </span>
                  <span className="rk">{e.head}</span>
                  <span className="rx">{e.text}</span>
                  <span className={`rs ${e.subTone ?? ""}`}>{e.sub}</span>
                </button>
                {isOpen && e.traceId ? <TraceDetail pid={pid} id={e.traceId} /> : null}
                {isOpen && e.trade ? <ClosedDetail t={e.trade} /> : null}
                {isOpen && e.journal ? <div className="lm-recb lm-prose" dangerouslySetInnerHTML={{ __html: journalHtml(e.journal) }} /> : null}
              </div>
            );
          })}
          {readingMore ? <p className="lm-empty">Still reading the rest of the record…</p> : null}
          {shown.length > show ? (
            <button type="button" className="lm-btn" style={{ marginTop: 12 }} onClick={() => setShow(show + 80)}>
              Show More, {shown.length - show} Left
            </button>
          ) : null}
        </>
      ) : readingMore ? (
        <p className="lm-empty">Reading the record…</p>
      ) : (
        <p className="lm-empty">{day ? `Nothing recorded on ${shortDate(day)}.` : "Nothing in the record matches this."}</p>
      )}
      <details className="lm-dt" style={{ marginTop: 18 }}>
        <summary>{stateQ.isLoading ? "Raw Snapshots" : `Raw Snapshots, ${all.length} Sessions`}</summary>
        <table className="lm-tb">
          <thead>
            <tr>
              <th>Date</th>
              <th className="r">Equity</th>
              <th className="r">Cash</th>
              <th className="r">Positions</th>
              <th className="r">Day P&amp;L</th>
              <th className="r">Day %</th>
            </tr>
          </thead>
          <tbody>
            {[...all].reverse().map((s) => (
              <tr key={s.date}>
                <td>{shortDate(s.date)}</td>
                <td className="r">{usd(s.total_equity)}</td>
                <td className="r">{usd(s.cash)}</td>
                <td className="r">{usd(s.positions_value)}</td>
                <td className={`r ${s.day_pnl >= 0 ? "pos" : "neg"}`}>{usd(s.day_pnl, { sign: true })}</td>
                <td className="r">{pct(s.day_pnl_pct)}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </details>
    </section>
  );
}
