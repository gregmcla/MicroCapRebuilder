/**
 * AnalysisTheater — the honest loading experience for an analyze run.
 *
 * Design law: nothing on this screen is fiction. Every line is real pipeline
 * state polled from /analyze/progress (written by scripts/analysis_progress.py):
 * real position counts, real candidate scores, the PM's actual streamed
 * reasoning summaries, and an elapsed-vs-typical track calibrated from this
 * portfolio's own decision traces.
 *
 * Three acts:
 *   I   The desk boots — stage feed, each line landing with its real payload
 *   II  The deliberation — elapsed vs p25–p75 band + live thinking stream
 *   III Decisions land — thesis + counts resolve in place
 */
import { useEffect, useMemo, useRef, useState } from "react";
import { api } from "../lib/api";
import type { AnalyzeProgressDoc, AnalyzeStage } from "../lib/api";
import { useAnalysisStore, usePortfolioStore } from "../lib/store";
import { play } from "../lib/sounds";

const POLL_MS = 500;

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

// ── the component ─────────────────────────────────────────────────────────────

export function AnalysisTheater() {
  const activePortfolioId = usePortfolioStore((s) => s.activePortfolioId);
  const isAnalyzing = useAnalysisStore((s) => s.isAnalyzing);
  const activeMode = useAnalysisStore((s) => s.activeMode);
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
  // A run is (portfolio:mode, phase). A new analyze on any key resets the
  // theater for that run; when analyzing stops the run resolves and Act III
  // holds until expiry or dismissal.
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

  // Resolve + auto-close after Act III (timer callback setState — allowed).
  const isDone = doc?.status === "complete" || doc?.status === "failed";
  useEffect(() => {
    if (visible && isDone && !isAnalyzing) {
      const id = window.setTimeout(() => setExpired(true), 6000);
      return () => window.clearTimeout(id);
    }
  }, [visible, isDone, isAnalyzing]);

  if (!visible) return null;

  // ── derived display state ──────────────────────────────────────────────────
  const byName = new Map(stages.map((s) => [s.name, s]));
  const reading = byName.get("pm_reading");
  const decided = byName.get("pm_decided");
  const doneStage = byName.get("done");
  const failedStage = byName.get("failed");
  const cached = doneStage?.payload?.cached === true;

  // Elapsed in the deliberation specifically (what the typical band measures)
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
  const aiMode = str(doneStage?.payload?.ai_mode);

  return (
    <div
      className="fixed inset-0 z-50 flex items-center justify-center"
      style={{ background: "rgba(10,10,11,0.9)", backdropFilter: "blur(6px)" }}
      role="status"
      aria-live="polite"
    >
      <div
        className="w-full flex flex-col"
        style={{
          maxWidth: 620,
          maxHeight: "82vh",
          background: "var(--color-bg-surface)",
          border: "1px solid var(--color-border-3)",
          borderRadius: "var(--radius)",
          boxShadow: "0 0 80px rgba(124,92,252,0.10)",
          overflow: "hidden",
        }}
      >
        {/* header */}
        <div
          className="flex items-center justify-between px-5 py-3"
          style={{ borderBottom: "1px solid var(--color-border-1)" }}
        >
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
              style={{
                fontFamily: "var(--font-mono)",
                fontSize: 11,
                letterSpacing: "0.14em",
                color: "var(--color-text-2)",
              }}
            >
              {isDone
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
                    : "THE DESK IS WORKING"}
            </span>
          </div>
          <span
            style={{ fontFamily: "var(--font-mono)", fontSize: 11, color: "var(--color-text-muted)" }}
            className="tabular-nums"
          >
            {activePortfolioId} · {(nowElapsedMs / 1000).toFixed(0)}s
          </span>
        </div>

        {/* Act I — the desk feed */}
        <div className="px-5 py-4" style={{ fontFamily: "var(--font-mono)", fontSize: 12 }}>
          {feedLines.length === 0 && (
            <div style={{ color: "var(--color-text-muted)" }}>▸ opening the desk…</div>
          )}
          {feedLines.map((line, i) => (
            <div
              key={i}
              className={reducedMotion ? undefined : "animate-[fadeUp_0.35s_ease-out_both]"}
              style={{ color: "var(--color-text-2)", padding: "2px 0" }}
            >
              <span style={{ color: "var(--color-accent)" }}>▸ </span>
              {line}
            </div>
          ))}
          {/* live counter during the scan's scoring stretch — overwrites in place */}
          {scoringLive && (
            <div className="tabular-nums" style={{ color: "var(--color-text-secondary)", padding: "2px 0" }}>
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

        {/* Act II — the deliberation window */}
        {inDeliberation && (
          <div
            className="mx-5 mb-4 px-4 py-3"
            style={{
              background: "var(--color-bg-elevated)",
              border: "1px solid var(--color-accent-border)",
              borderRadius: "var(--radius-sm)",
            }}
          >
            {/* elapsed vs typical — real percentiles from this book's own traces */}
            {deliberationMs !== null && (
              <div className="mb-2">
                <div
                  className="flex justify-between tabular-nums"
                  style={{ fontFamily: "var(--font-mono)", fontSize: 10, color: "var(--color-text-secondary)" }}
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

            {/* live thinking stream — the PM's actual reasoning summaries */}
            {thinking ? (
              <div
                ref={thinkingRef}
                style={{
                  fontFamily: "var(--font-mono)",
                  fontSize: 11,
                  lineHeight: 1.65,
                  color: "var(--color-text-secondary)",
                  maxHeight: 150,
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
              <div
                style={{ fontFamily: "var(--font-mono)", fontSize: 11, color: "var(--color-text-muted)" }}
              >
                reading the briefing{outputChars === 0 ? "…" : ""}
              </div>
            )}
            {outputChars > 0 && (
              <div
                className="mt-2 tabular-nums"
                style={{ fontFamily: "var(--font-mono)", fontSize: 10, color: "var(--color-text-muted)" }}
              >
                writing the plan · {outputChars.toLocaleString()} chars
              </div>
            )}
          </div>
        )}

        {/* Act III — decisions land */}
        {isDone && !failedStage && (
          <div className="mx-5 mb-4 px-4 py-3" style={{ background: "var(--color-bg-elevated)", borderRadius: "var(--radius-sm)", border: "1px solid var(--color-border-1)" }}>
            <div
              className="tabular-nums"
              style={{ fontFamily: "var(--font-mono)", fontSize: 12, color: "var(--color-profit)" }}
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
          <div className="mx-5 mb-4 px-4 py-3" style={{ background: "var(--color-loss-dim)", borderRadius: "var(--radius-sm)", border: "1px solid var(--color-loss)" }}>
            <div style={{ fontFamily: "var(--font-mono)", fontSize: 12, color: "var(--color-loss)" }}>
              ✗ {str(failedStage.payload?.error) ?? "analysis failed"}
            </div>
          </div>
        )}

        {/* footer */}
        <div
          className="flex items-center justify-end px-5 py-2.5"
          style={{ borderTop: "1px solid var(--color-border-1)" }}
        >
          <button
            onClick={() => setDismissed(true)}
            style={{
              fontFamily: "var(--font-mono)",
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
    </div>
  );
}
