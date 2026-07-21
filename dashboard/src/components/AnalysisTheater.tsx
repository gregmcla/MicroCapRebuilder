/**
 * AnalysisTheater — the honest loading experience for an analyze run.
 *
 * Design law: nothing on this screen is fiction. Every pixel is real pipeline
 * state polled from /analyze/progress (written by scripts/analysis_progress.py).
 *
 * The Observatory (2026-07-06): a full-bleed polar score-space where every
 * star is a named ticker (see ObservatoryCanvas for the geometry laws), with
 * an instrument stack reading the real funnel and a console strip carrying
 * the three acts:
 *   I   The sieve — scan stages land; the radar arm sweeps the real counter
 *   II  The mind — elapsed vs p25–p75 band + the PM's live thinking stream
 *   III The tape — the PM's actual picks stamp in with the thesis
 */
import { useEffect, useMemo, useRef, useState } from "react";
import { api } from "../lib/api";
import type { AnalyzeProgressDoc, AnalyzeStage } from "../lib/api";
import { useAnalysisStore, usePortfolioStore, useUIStore } from "../lib/store";
import { play } from "../lib/sounds";
import { ObservatoryCanvas } from "./ObservatoryCanvas";

const POLL_MS = 500;
const RAIL_W = 430; // console rail width — the canvas insets by this so the full circle stays visible

// ── tiny helpers ──────────────────────────────────────────────────────────────

function useReducedMotion(): boolean {
  const [reduced, setReduced] = useState(
    () => window.matchMedia("(prefers-reduced-motion: reduce)").matches,
  );
  useEffect(() => {
    const mq = window.matchMedia("(prefers-reduced-motion: reduce)");
    const onChange = () => setReduced(mq.matches);
    mq.addEventListener("change", onChange);
    return () => mq.removeEventListener("change", onChange);
  }, []);
  return reduced;
}

function num(v: unknown): number | null {
  return typeof v === "number" && Number.isFinite(v) ? v : null;
}
function str(v: unknown): string | null {
  return typeof v === "string" && v ? v : null;
}
function strArr(v: unknown): string[] {
  return Array.isArray(v) ? v.filter((x): x is string => typeof x === "string" && !!x) : [];
}
function fmt$(v: number): string {
  return `$${Math.round(v).toLocaleString()}`;
}

/** Render one completed stage as a terse desk-feed line with its REAL payload. */
function stageLine(s: AnalyzeStage): string | null {
  const p = s.payload ?? {};
  switch (s.name) {
    case "watchlist_fresh": {
      const age = num(p.age_hours);
      return `watchlist fresh${age !== null ? ` (${age.toFixed(1)}h)` : ""}`;
    }
    case "scan_started": {
      const reason = str(p.reason);
      if (reason) return `${reason} — running discovery scan`;
      const age = num(p.previous_age_hours);
      return `watchlist ${age !== null ? `${age.toFixed(1)}h stale` : "missing"} — running discovery scan`;
    }
    case "scan_universe": {
      const n = num(p.tickers);
      return `scan universe assembled — ${n ?? "?"} tickers`;
    }
    case "scan_bars_ready": {
      const covered = num(p.covered);
      const universe = num(p.universe);
      const secs = num(p.secs);
      return `price history loaded — ${covered ?? "?"}/${universe ?? "?"} tickers${secs !== null ? ` (${secs.toFixed(0)}s)` : ""}`;
    }
    case "scan_prefiltered": {
      const universe = num(p.universe);
      const survivors = num(p.survivors);
      return `price/volume pre-filter — ${universe ?? "?"} → ${survivors ?? "?"} worth scoring`;
    }
    case "scan_scored": {
      const scored = num(p.scored);
      const candidates = num(p.candidates);
      const secs = num(p.secs);
      return `scored ${scored ?? "?"} tickers — ${candidates ?? "?"} candidates above threshold${secs !== null ? ` (${secs.toFixed(0)}s)` : ""}`;
    }
    case "scan_failed": {
      return `⚠ scan failed — analyzing on the existing watchlist`;
    }
    case "watchlist_refreshed": {
      const discovered = num(p.discovered);
      const active = num(p.active);
      if (discovered !== null || active !== null) {
        return `watchlist rebuilt — ${discovered ?? "?"} discovered · ${active ?? "?"} active`;
      }
      const age = num(p.previous_age_hours);
      return `watchlist was ${age !== null ? `${age.toFixed(1)}h stale` : "stale"} — rescanned`;
    }
    case "books_loaded": {
      const n = num(p.positions);
      const eq = num(p.equity);
      const cash = num(p.cash);
      return `books loaded — ${n ?? "?"} positions · ${eq !== null ? fmt$(eq) : "?"} · cash ${cash !== null ? fmt$(cash) : "?"}`;
    }
    case "stops_checked": {
      const n = num(p.flagged) ?? 0;
      const tickers = Array.isArray(p.tickers) ? (p.tickers as string[]).join(", ") : "";
      return n === 0 ? "stop/target sweep — none flagged" : `stop/target sweep — ${n} flagged (${tickers})`;
    }
    case "scored": {
      const n = num(p.candidates) ?? 0;
      const top = Array.isArray(p.top)
        ? (p.top as { ticker?: string; score?: number }[])
            .map((c) => `${c.ticker} ${c.score}`)
            .join(" · ")
        : "";
      return `scored ${n} candidates${top ? ` — top: ${top}` : ""}`;
    }
    case "pm_reading": {
      const chars = num(p.prompt_chars);
      const model = str(p.model) ?? "";
      const effort = str(p.effort);
      return `briefing sent — ${chars !== null ? `${chars.toLocaleString()} chars` : ""} · ${model.replace("claude-", "")}${effort && effort !== "off" ? ` · effort ${effort}` : ""}`;
    }
    default:
      return null; // pm_decided / done / failed render in Acts II–III, not the feed
  }
}

const mono: React.CSSProperties = { fontFamily: "var(--font-mono)" };

/** One instrument row: small label, big honest numeral. */
function Instrument({ label, value, live }: { label: string; value: string; live?: boolean }) {
  return (
    <div style={{ marginBottom: 14 }}>
      <div
        style={{
          ...mono,
          fontSize: 9,
          letterSpacing: "0.18em",
          color: "var(--color-text-muted)",
        }}
      >
        {label}
      </div>
      <div
        className="tabular-nums"
        style={{
          ...mono,
          fontSize: 26,
          fontWeight: 300,
          lineHeight: 1.1,
          color: live ? "var(--color-accent)" : "var(--color-text-2)",
        }}
      >
        {value}
      </div>
    </div>
  );
}

// ── the component ─────────────────────────────────────────────────────────────

export function AnalysisTheater() {
  const activePortfolioId = usePortfolioStore((s) => s.activePortfolioId);
  const isAnalyzing = useAnalysisStore((s) => s.isAnalyzing);
  const activeMode = useAnalysisStore((s) => s.activeMode);
  const requestActionsTab = useUIStore((s) => s.requestActionsTab);
  const reducedMotion = useReducedMotion();

  const [doc, setDoc] = useState<AnalyzeProgressDoc | null>(null);
  const [dismissed, setDismissed] = useState(false);
  const [expired, setExpired] = useState(false);
  const [runKey, setRunKey] = useState<{ key: string; phase: "running" | "resolved" } | null>(null);
  const [tick, setTick] = useState(0); // local 250ms clock for the elapsed readout
  const seenStages = useRef<number>(0);
  const thinkingRef = useRef<HTMLDivElement | null>(null);

  // Run lifecycle via render-phase state adjustment (the React-sanctioned
  // "adjust state when props change" pattern — state only, no refs in render).
  const currentKey = `${activePortfolioId}:${activeMode}`;
  if (
    isAnalyzing &&
    activePortfolioId !== "overview" &&
    (runKey === null || runKey.key !== currentKey || runKey.phase !== "running")
  ) {
    setRunKey({ key: currentKey, phase: "running" });
    setDismissed(false);
    setExpired(false);
    setDoc(null);
  }
  if (!isAnalyzing && runKey?.phase === "running") {
    setRunKey({ key: runKey.key, phase: "resolved" });
  }

  const visible =
    runKey !== null &&
    runKey.key === currentKey &&
    activePortfolioId !== "overview" &&
    !dismissed &&
    (runKey.phase === "running" || (doc !== null && !expired));

  // Poll the progress file while visible.
  useEffect(() => {
    if (!visible || activePortfolioId === "overview") return;
    let cancelled = false;
    const poll = async () => {
      try {
        const d = await api.analyzeProgress(activePortfolioId, activeMode);
        if (!cancelled) setDoc(d);
      } catch {
        /* transient poll miss — keep last doc */
      }
    };
    poll();
    const id = window.setInterval(poll, POLL_MS);
    return () => {
      cancelled = true;
      window.clearInterval(id);
    };
  }, [visible, activePortfolioId, activeMode]);

  // Local clock for smooth elapsed display between polls.
  useEffect(() => {
    if (!visible) return;
    const id = window.setInterval(() => setTick((t) => t + 1), 250);
    return () => window.clearInterval(id);
  }, [visible]);

  const stages = useMemo(() => doc?.stages ?? [], [doc]);
  const feedLines = useMemo(
    () => stages.map(stageLine).filter((l): l is string => l !== null),
    [stages],
  );

  // Sound tick on each newly landed stage (subtle; respects the app's audio).
  useEffect(() => {
    if (doc === null) {
      seenStages.current = 0; // new run — reset the tick counter
      return;
    }
    if (stages.length > seenStages.current) {
      if (seenStages.current > 0) play("tick"); // skip the very first burst
      seenStages.current = stages.length;
    }
  }, [doc, stages]);

  // Auto-scroll the thinking stream.
  useEffect(() => {
    const el = thinkingRef.current;
    if (el) el.scrollTop = el.scrollHeight;
  }, [doc?.thinking]);

  // Escape always exits the theater — there must never be a trapped state.
  useEffect(() => {
    if (!visible) return;
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape") setDismissed(true);
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [visible]);

  // Resolve after Act III. Runs that produced real decisions HOLD until the
  // user dismisses them (the debrief is the payoff — never yank it away);
  // cached / failed / empty runs auto-close after a beat.
  const isDone = doc?.status === "complete" || doc?.status === "failed";
  const hasDecisions =
    (doc?.stages ?? []).some(
      (s) => s.name === "done" && Array.isArray(s.payload?.actions) && (s.payload.actions as unknown[]).length > 0,
    );
  useEffect(() => {
    if (visible && isDone && !isAnalyzing && !hasDecisions) {
      const id = window.setTimeout(() => setExpired(true), 8000);
      return () => window.clearTimeout(id);
    }
  }, [visible, isDone, isAnalyzing, hasDecisions]);

  if (!visible) return null;

  // ── derived display state ──────────────────────────────────────────────────
  const byName = new Map(stages.map((s) => [s.name, s]));
  const reading = byName.get("pm_reading");
  const decided = byName.get("pm_decided");
  const doneStage = byName.get("done");
  const failedStage = byName.get("failed");
  const cached = doneStage?.payload?.cached === true;

  void tick; // re-render driver
  const nowElapsedMs = doc?.elapsed_ms ?? 0;
  const readAt = reading ? reading.at_ms : null;
  const deliberationMs = readAt !== null && !decided ? Math.max(0, nowElapsedMs - readAt) : null;
  const typical = doc?.typical_call_ms ?? null;
  const scaleMax = typical ? typical.p90 * 1.35 : 120_000;

  const inDeliberation = !!reading && !decided && !isDone;
  const thinking = doc?.thinking ?? "";
  const outputChars = doc?.output_chars ?? 0;

  // Scan act: discovery announced but not yet resolved (rebuilt or failed).
  const inScan =
    byName.has("scan_started") &&
    !byName.has("watchlist_refreshed") &&
    !byName.has("scan_failed") &&
    !isDone;
  const scoring = doc?.counters?.scoring;
  const scoringLive = inScan && !byName.has("scan_scored") && scoring != null;

  const thesis = str(decided?.payload?.thesis);
  const approvedN = num(doneStage?.payload?.approved);
  const proposedN = num(doneStage?.payload?.proposed);
  const vetoedN = num(doneStage?.payload?.vetoed);
  const aiMode = str(doneStage?.payload?.ai_mode);

  // Debrief tickets — the actual executable actions from the run.
  interface DebriefAction {
    ticker: string;
    type: string;
    shares: number | null;
    price: number | null;
    stop: number | null;
    target: number | null;
    reason: string;
  }
  const actions: DebriefAction[] = Array.isArray(doneStage?.payload?.actions)
    ? (doneStage.payload.actions as Record<string, unknown>[]).map((a) => ({
        ticker: str(a.ticker) ?? "?",
        type: str(a.type) ?? "?",
        shares: num(a.shares),
        price: num(a.price),
        stop: num(a.stop),
        target: num(a.target),
        reason: str(a.reason) ?? "",
      }))
    : [];
  const debrief = isDone && !failedStage && !cached && actions.length > 0;

  // Instrument stack — the real funnel, row by row as facts land.
  const universeN = num(byName.get("scan_universe")?.payload?.tickers);
  const survivorsN = num(byName.get("scan_prefiltered")?.payload?.survivors);
  const scanScoredN = num(byName.get("scan_scored")?.payload?.scored);
  const scanCandidatesN = num(byName.get("scan_scored")?.payload?.candidates);
  const watchCandidatesN = num(byName.get("scored")?.payload?.candidates);
  const positionsN = num(byName.get("books_loaded")?.payload?.positions);

  // Churn vs last run — both candidate sets are real, so the diff is too.
  const currentCast = Array.isArray(byName.get("scored")?.payload?.cast)
    ? (byName.get("scored")!.payload.cast as { t?: string }[]).map((c) => c.t ?? "").filter(Boolean)
    : [];
  const prevCast = strArr(doc?.previous?.candidates);
  let churn: string | null = null;
  if (prevCast.length > 0 && currentCast.length > 0) {
    const cur = new Set(currentCast);
    const prev = new Set(prevCast);
    const returned = currentCast.filter((t) => prev.has(t)).length;
    const fell = prevCast.filter((t) => !cur.has(t)).length;
    churn = `${returned} returned · ${currentCast.length - returned} new · ${fell} fell out`;
  }

  const statusLabel = isDone
    ? failedStage
      ? "ANALYSIS FAILED"
      : cached
        ? "SERVED FROM LAST RUN"
        : "DECISIONS IN"
    : inDeliberation
      ? thinking
        ? "THE PM IS DELIBERATING"
        : "THE PM IS READING"
      : inScan
        ? "SCANNING THE MARKET"
        : "THE DESK IS WORKING";

  return (
    <div
      className="fixed inset-0 z-50"
      style={{ background: "rgb(7,7,10)" }}
      role="status"
      aria-live="polite"
    >
      {/* the sky — centers itself in the space the console rail leaves free */}
      <ObservatoryCanvas
        doc={doc}
        reducedMotion={reducedMotion}
        insetLeft={166}
        insetRight={debrief ? 0 : RAIL_W}
      />

      {/* top bar — status left, book + clock right */}
      <div className="absolute top-0 left-0 right-0 z-10 flex items-start justify-between px-6 pt-5 pointer-events-none">
        <div className="flex items-center gap-3">
          <span
            className="inline-block rounded-full"
            style={{
              width: 8,
              height: 8,
              background: isDone
                ? failedStage
                  ? "var(--color-loss)"
                  : "var(--color-profit)"
                : "var(--color-accent)",
              animation: !isDone && !reducedMotion ? "pulse-slow 1.6s infinite" : undefined,
            }}
          />
          <span
            style={{ ...mono, fontSize: 11, letterSpacing: "0.16em", color: "var(--color-text-2)" }}
          >
            {statusLabel}
          </span>
        </div>
        <span
          className="tabular-nums"
          style={{ ...mono, fontSize: 11, color: "var(--color-text-muted)" }}
        >
          {activePortfolioId} · {(nowElapsedMs / 1000).toFixed(0)}s
        </span>
      </div>

      {/* instrument stack — the funnel, as it actually narrows */}
      <div className="absolute left-6 top-16 pointer-events-none" style={{ width: 150 }}>
        {universeN !== null && <Instrument label="UNIVERSE" value={universeN.toLocaleString()} />}
        {survivorsN !== null && <Instrument label="SURVIVORS" value={survivorsN.toLocaleString()} />}
        {scoringLive && scoring && (
          <Instrument
            label="SCORING"
            value={`${scoring.current.toLocaleString()}${scoring.total !== null ? ` / ${scoring.total.toLocaleString()}` : ""}`}
            live
          />
        )}
        {!scoringLive && scanScoredN !== null && (
          <Instrument label="SCORED" value={scanScoredN.toLocaleString()} />
        )}
        {(watchCandidatesN ?? scanCandidatesN) !== null && (
          <Instrument
            label="CANDIDATES"
            value={(watchCandidatesN ?? scanCandidatesN ?? 0).toLocaleString()}
          />
        )}
        {positionsN !== null && <Instrument label="HOLDINGS" value={positionsN.toLocaleString()} />}
        {churn && (
          <div style={{ ...mono, fontSize: 9, lineHeight: 1.7, color: "var(--color-text-muted)" }}>
            VS LAST RUN
            <br />
            {churn}
          </div>
        )}
      </div>

      {/* console rail — the acts live in a full-height column on the right so
          the sky is never occluded (the canvas insets itself to match).
          Steps aside once the debrief takes the stage. */}
      {!debrief && (
      <div
        className="absolute top-0 right-0 bottom-0 flex flex-col"
        style={{
          width: `min(${RAIL_W}px, 44vw)`,
          background: "rgba(11,11,17,0.84)",
          backdropFilter: "blur(12px)",
          borderLeft: "1px solid var(--color-border-3)",
          boxShadow: "-24px 0 90px rgba(124,92,252,0.10)",
          overflow: "hidden",
        }}
      >
        {/* Act I — the desk feed (latest lines; top-bar clock sits above) */}
        <div className="px-5 pb-3" style={{ ...mono, fontSize: 11.5, paddingTop: 52 }}>
          {feedLines.length === 0 && (
            <div style={{ color: "var(--color-text-muted)" }}>▸ opening the desk…</div>
          )}
          {feedLines.slice(-8).map((line, i) => (
            <div
              key={`${feedLines.length}-${i}`}
              className={reducedMotion ? undefined : "animate-[fadeUp_0.35s_ease-out_both]"}
              style={{ color: "var(--color-text-2)", padding: "1.5px 0" }}
            >
              <span style={{ color: "var(--color-accent)" }}>▸ </span>
              {line}
            </div>
          ))}
          {scoringLive && scoring && (
            <div className="tabular-nums" style={{ color: "var(--color-text-secondary)", padding: "1.5px 0" }}>
              <span
                style={{
                  color: "var(--color-accent)",
                  animation: reducedMotion ? undefined : "pulse-fast 0.9s infinite",
                }}
              >
                ▸{" "}
              </span>
              scoring {scoring.current.toLocaleString()}
              {scoring.total !== null ? `/${scoring.total.toLocaleString()}` : ""}…
            </div>
          )}
        </div>

        {/* Act II — the deliberation window (fills the rail; the PM's stream
            gets the room it deserves instead of a 130px slit) */}
        {inDeliberation && (
          <div
            className="mx-4 mb-3 px-4 py-3 flex flex-col"
            style={{
              flex: 1,
              minHeight: 0,
              background: "rgba(20,18,30,0.9)",
              border: "1px solid var(--color-accent-border)",
              borderRadius: "var(--radius-sm)",
            }}
          >
            {deliberationMs !== null && (
              <div className="mb-2">
                <div
                  className="flex justify-between tabular-nums"
                  style={{ ...mono, fontSize: 10, color: "var(--color-text-secondary)" }}
                >
                  <span>{(deliberationMs / 1000).toFixed(0)}s deliberating</span>
                  {typical && (
                    <span>
                      this desk: typically {(typical.p25 / 1000).toFixed(0)}–{(typical.p75 / 1000).toFixed(0)}s
                      (n={typical.n})
                    </span>
                  )}
                </div>
                <div
                  className="relative mt-1"
                  style={{ height: 3, background: "var(--color-surface-3)", borderRadius: 2 }}
                >
                  {typical && (
                    <div
                      className="absolute top-0 h-full"
                      style={{
                        left: `${Math.min(100, (typical.p25 / scaleMax) * 100)}%`,
                        width: `${Math.min(100, ((typical.p75 - typical.p25) / scaleMax) * 100)}%`,
                        background: "var(--color-accent-dim)",
                        borderRadius: 2,
                      }}
                    />
                  )}
                  <div
                    className="absolute top-[-2px]"
                    style={{
                      left: `calc(${Math.min(98, (deliberationMs / scaleMax) * 100)}% - 1px)`,
                      width: 2,
                      height: 7,
                      background: "var(--color-accent)",
                      borderRadius: 1,
                    }}
                  />
                </div>
              </div>
            )}

            {thinking ? (
              <div
                ref={thinkingRef}
                style={{
                  ...mono,
                  fontSize: 11,
                  lineHeight: 1.65,
                  color: "var(--color-text-secondary)",
                  flex: 1,
                  minHeight: 0,
                  overflowY: "auto",
                  maskImage: "linear-gradient(to bottom, transparent 0, black 14px)",
                }}
              >
                {thinking}
                {!reducedMotion && (
                  <span style={{ color: "var(--color-accent)", animation: "pulse-fast 0.9s infinite" }}>▍</span>
                )}
              </div>
            ) : (
              <div style={{ ...mono, fontSize: 11, color: "var(--color-text-muted)" }}>
                reading the briefing{outputChars === 0 ? "…" : ""}
              </div>
            )}
            {outputChars > 0 && (
              <div
                className="mt-2 tabular-nums"
                style={{ ...mono, fontSize: 10, color: "var(--color-text-muted)" }}
              >
                writing the plan · {outputChars.toLocaleString()} chars
              </div>
            )}
          </div>
        )}

        {/* Act III — decisions land */}
        {isDone && !failedStage && (
          <div
            className="mx-4 mb-3 px-4 py-3"
            style={{
              background: "rgba(20,18,30,0.9)",
              borderRadius: "var(--radius-sm)",
              border: "1px solid var(--color-border-1)",
            }}
          >
            <div
              className="tabular-nums"
              style={{ ...mono, fontSize: 12, color: "var(--color-profit)" }}
            >
              ✓ {cached
                ? "no fresh run needed — last analysis is <60s old"
                : `${proposedN ?? 0} proposal${proposedN === 1 ? "" : "s"} · ${approvedN ?? 0} approved${aiMode === "mechanical_fallback" ? " · ⚠ AI BYPASSED (mechanical fallback)" : ""}`}
            </div>
            {thesis && (
              <div className="mt-2" style={{ fontSize: 12, lineHeight: 1.6, color: "var(--color-text-2)" }}>
                “{thesis}”
              </div>
            )}
          </div>
        )}
        {failedStage && (
          <div
            className="mx-4 mb-3 px-4 py-3"
            style={{
              background: "var(--color-loss-dim)",
              borderRadius: "var(--radius-sm)",
              border: "1px solid var(--color-loss)",
            }}
          >
            <div style={{ ...mono, fontSize: 12, color: "var(--color-loss)" }}>
              ✗ {str(failedStage.payload?.error) ?? "analysis failed"}
            </div>
          </div>
        )}

        {/* footer — pinned to the rail's bottom edge */}
        <div
          className="flex items-center justify-end px-5 py-2"
          style={{ borderTop: "1px solid var(--color-border-1)", marginTop: "auto" }}
        >
          <button
            onClick={() => setDismissed(true)}
            style={{
              ...mono,
              fontSize: 10,
              letterSpacing: "0.1em",
              color: "var(--color-text-secondary)",
              padding: "4px 10px",
            }}
          >
            {isDone ? "CLOSE" : "WATCH IN BACKGROUND"}
          </button>
        </div>
      </div>
      )}

      {/* THE DEBRIEF — the whole run, told once, held until dismissed.
          Centering lives on the wrapper; the fadeUp animation lives on the
          panel — an animation's transform keyframes override an inline
          translate(-50%,-50%), which shoved the panel (and its footer
          buttons) off-screen on 2026-07-06. Never combine them. */}
      {debrief && (
        <div className="absolute inset-0 flex items-center justify-center pointer-events-none">
        <div
          className={`flex flex-col${reducedMotion ? "" : " animate-[fadeUp_0.5s_ease-out_both]"}`}
          style={{
            // pointerEvents lives here and NOT as a `pointer-events-auto` class.
            // The wrapper is pointer-events-none, so this single property is the
            // only thing that makes the debrief's buttons clickable. As a class it
            // sat glued to the `${...}` interpolation above — Tailwind's scanner
            // reads that as one unrecognizable token, never emitted the utility,
            // and the whole panel went inert (ESC was the only way out, 2026-07-21).
            // An inline style cannot be lost to a scanner miss. Never move it back.
            pointerEvents: "auto",
            width: "min(760px, calc(100vw - 32px))",
            maxHeight: "86vh",
            background: "rgba(13,13,18,0.92)",
            backdropFilter: "blur(12px)",
            border: "1px solid var(--color-border-3)",
            borderRadius: "var(--radius)",
            boxShadow: "0 0 120px rgba(124,92,252,0.16)",
            overflow: "hidden",
          }}
        >
          <div className="px-6 pt-5 pb-4 overflow-y-auto" style={{ minHeight: 0 }}>
            {/* headline */}
            <div style={{ ...mono, fontSize: 10, letterSpacing: "0.2em", color: "var(--color-text-muted)" }}>
              THE RUN · {activePortfolioId} · {(nowElapsedMs / 1000).toFixed(0)}s
            </div>
            <div
              style={{
                ...mono,
                fontSize: 22,
                fontWeight: 300,
                letterSpacing: "0.08em",
                color: "var(--color-profit)",
                margin: "4px 0 14px",
              }}
            >
              DECISIONS IN
              {aiMode === "mechanical_fallback" && (
                <span style={{ fontSize: 12, color: "var(--color-loss)", marginLeft: 12 }}>
                  ⚠ AI BYPASSED (mechanical fallback)
                </span>
              )}
            </div>

            {/* the funnel — how the market narrowed to these trades */}
            <div
              className="flex flex-wrap items-baseline gap-x-2 gap-y-1 tabular-nums"
              style={{ ...mono, fontSize: 12, color: "var(--color-text-2)", marginBottom: 16 }}
            >
              {[
                ["universe", universeN],
                ["survivors", survivorsN],
                ["scored", scanScoredN],
                ["candidates", watchCandidatesN ?? scanCandidatesN],
                ["proposed", proposedN],
                ["approved", approvedN],
              ]
                .filter(([, v]) => v !== null && v !== undefined)
                .map(([label, v], i) => (
                  <span key={label as string}>
                    {i > 0 && <span style={{ color: "var(--color-text-muted)", margin: "0 6px" }}>→</span>}
                    <span style={{ fontSize: 16, color: "var(--color-text)" }}>
                      {(v as number).toLocaleString()}
                    </span>
                    <span style={{ fontSize: 9, letterSpacing: "0.12em", color: "var(--color-text-muted)", marginLeft: 4 }}>
                      {(label as string).toUpperCase()}
                    </span>
                  </span>
                ))}
              {vetoedN !== null && vetoedN > 0 && (
                <span style={{ fontSize: 10, color: "var(--color-loss)", marginLeft: 8 }}>
                  ({vetoedN} vetoed)
                </span>
              )}
            </div>

            {/* the tickets */}
            <div className="grid gap-2" style={{ gridTemplateColumns: "repeat(auto-fill, minmax(330px, 1fr))" }}>
              {actions.map((a, i) => {
                const buy = a.type === "BUY";
                const notional = a.shares !== null && a.price !== null ? a.shares * a.price : null;
                return (
                  <div
                    key={`${a.type}-${a.ticker}-${i}`}
                    className={reducedMotion ? undefined : "animate-[fadeUp_0.4s_ease-out_both]"}
                    style={{
                      animationDelay: reducedMotion ? undefined : `${0.15 + i * 0.12}s`,
                      background: buy ? "rgba(40,180,110,0.06)" : "rgba(220,80,80,0.06)",
                      border: `1px solid ${buy ? "var(--color-profit)" : "var(--color-loss)"}`,
                      borderRadius: "var(--radius-sm)",
                      padding: "10px 14px",
                    }}
                  >
                    <div className="flex items-baseline justify-between">
                      <span style={{ ...mono, fontSize: 15, color: buy ? "var(--color-profit)" : "var(--color-loss)" }}>
                        {a.type} {a.ticker}
                      </span>
                      {notional !== null && (
                        <span className="tabular-nums" style={{ ...mono, fontSize: 13, color: "var(--color-text)" }}>
                          {fmt$(notional)}
                        </span>
                      )}
                    </div>
                    <div
                      className="tabular-nums"
                      style={{ ...mono, fontSize: 10.5, color: "var(--color-text-secondary)", marginTop: 3 }}
                    >
                      {a.shares !== null ? `${a.shares.toLocaleString()} sh` : ""}
                      {a.price !== null ? ` @ $${a.price.toFixed(2)}` : ""}
                      {a.stop !== null ? ` · stop $${a.stop.toFixed(2)}` : ""}
                      {a.target !== null ? ` · target $${a.target.toFixed(2)}` : ""}
                    </div>
                    {a.reason && (
                      <div style={{ fontSize: 11, lineHeight: 1.5, color: "var(--color-text-2)", marginTop: 5 }}>
                        {a.reason}
                      </div>
                    )}
                  </div>
                );
              })}
            </div>

            {/* the thesis */}
            {thesis && (
              <div
                style={{
                  fontSize: 13,
                  lineHeight: 1.7,
                  color: "var(--color-text-2)",
                  borderLeft: "2px solid var(--color-accent)",
                  paddingLeft: 14,
                  margin: "16px 0 4px",
                }}
              >
                “{thesis}”
              </div>
            )}

            {/* how the mind worked */}
            <div style={{ ...mono, fontSize: 10, color: "var(--color-text-muted)", marginTop: 14, lineHeight: 1.8 }}>
              {(() => {
                const parts: string[] = [];
                if (reading && decided) {
                  parts.push(`deliberated ${((decided.at_ms - reading.at_ms) / 1000).toFixed(0)}s`);
                  if (typical) parts.push(`typical ${(typical.p25 / 1000).toFixed(0)}–${(typical.p75 / 1000).toFixed(0)}s`);
                }
                const ot = num(decided?.payload?.output_tokens);
                if (ot !== null) parts.push(`${ot.toLocaleString()} output tokens`);
                const model = str(reading?.payload?.model);
                if (model) parts.push(model.replace("claude-", ""));
                if (churn) parts.push(`vs last run: ${churn}`);
                return parts.join(" · ");
              })()}
            </div>
          </div>

          {/* the way forward */}
          <div
            className="flex items-center justify-end gap-3 px-6 py-3"
            style={{ borderTop: "1px solid var(--color-border-1)" }}
          >
            <button
              onClick={() => setDismissed(true)}
              style={{ ...mono, fontSize: 10, letterSpacing: "0.1em", color: "var(--color-text-secondary)", padding: "6px 10px" }}
            >
              CLOSE
            </button>
            <button
              onClick={() => {
                requestActionsTab();
                setDismissed(true);
              }}
              style={{
                ...mono,
                fontSize: 11,
                letterSpacing: "0.1em",
                color: "var(--color-bg)",
                background: "var(--color-accent)",
                borderRadius: "var(--radius-sm)",
                padding: "7px 16px",
              }}
            >
              REVIEW &amp; EXECUTE →
            </button>
          </div>
        </div>
        </div>
      )}
    </div>
  );
}
