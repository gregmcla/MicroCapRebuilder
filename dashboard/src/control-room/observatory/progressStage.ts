import type { AnalyzeStage } from "../../lib/api";

export type LiveVisualKind = "book" | "market" | "pm" | "status";

export interface LiveStageVisual {
  id: string;
  title: string;
  detail: string;
  kind: LiveVisualKind;
}

export interface RunCandidate {
  ticker: string;
  score: number;
  sector: string;
}

function n(value: unknown): number | null {
  return typeof value === "number" && Number.isFinite(value) ? value : null;
}

function text(value: unknown): string | null {
  return typeof value === "string" && value.trim() ? value.trim() : null;
}

function count(value: number | null, noun: string): string {
  return value == null ? noun : `${value.toLocaleString("en-US")} ${noun}`;
}

/** Human-readable copy for the backend's literal progress events. No event is
 * synthesized here: unknown events retain their backend name. */
export function progressStageVisual(stage: AnalyzeStage | undefined): LiveStageVisual | null {
  if (!stage) return null;
  const p = stage.payload ?? {};
  switch (stage.name) {
    case "watchlist_fresh": {
      const age = n(p.age_hours);
      return {
        id: stage.name,
        title: "WATCHLIST READY",
        detail: age == null ? "Backend confirmed the existing watchlist." : `Backend confirmed the watchlist · ${age.toFixed(1)}h old.`,
        kind: "status",
      };
    }
    case "scan_started":
      return {
        id: stage.name,
        title: "DISCOVERY SCAN STARTED",
        detail: text(p.reason) ?? "The backend is refreshing a stale or missing watchlist.",
        kind: "market",
      };
    case "scan_universe":
      return {
        id: stage.name,
        title: "SCAN UNIVERSE ASSEMBLED",
        detail: count(n(p.tickers), "tickers reported by the backend."),
        kind: "market",
      };
    case "scan_bars_ready": {
      const covered = n(p.covered);
      const universe = n(p.universe);
      return {
        id: stage.name,
        title: "PRICE HISTORY LOADED",
        detail: covered == null ? "Backend completed its price-history step." : `${covered.toLocaleString("en-US")}${universe == null ? "" : ` / ${universe.toLocaleString("en-US")}`} tickers covered.`,
        kind: "market",
      };
    }
    case "scan_prefiltered": {
      const universe = n(p.universe);
      const survivors = n(p.survivors);
      return {
        id: stage.name,
        title: "PRICE/VOLUME PREFILTER COMPLETE",
        detail: universe == null || survivors == null ? "Backend reported its prefilter complete." : `${universe.toLocaleString("en-US")} → ${survivors.toLocaleString("en-US")} survivors.`,
        kind: "market",
      };
    }
    case "scan_scored": {
      const scored = n(p.scored);
      const candidates = n(p.candidates);
      return {
        id: stage.name,
        title: "DISCOVERY SCORING COMPLETE",
        detail: `${count(scored, "tickers scored")}${candidates == null ? "." : ` · ${candidates.toLocaleString("en-US")} candidates reported.`}`,
        kind: "market",
      };
    }
    case "scan_failed":
      return {
        id: stage.name,
        title: "DISCOVERY SCAN FAILED",
        detail: text(p.error) ?? "Analyze is continuing on the existing watchlist, as reported by the backend.",
        kind: "status",
      };
    case "watchlist_refreshed":
      return {
        id: stage.name,
        title: "WATCHLIST REFRESHED",
        detail: `${count(n(p.discovered), "names discovered")}${n(p.active) == null ? "." : ` · ${n(p.active)!.toLocaleString("en-US")} active.`}`,
        kind: "market",
      };
    case "books_loaded": {
      const positions = n(p.positions);
      const equity = n(p.equity);
      return {
        id: stage.name,
        title: "BOOKS LOADED",
        detail: `${count(positions, "positions")}${equity == null ? "." : ` · $${Math.round(equity).toLocaleString("en-US")} equity.`}`,
        kind: "book",
      };
    }
    case "stops_checked": {
      const flagged = n(p.flagged);
      return {
        id: stage.name,
        title: "STOPS CHECKED",
        detail: flagged == null ? "Backend completed its stop/target sweep." : `${flagged.toLocaleString("en-US")} position${flagged === 1 ? "" : "s"} flagged.`,
        kind: "book",
      };
    }
    case "scored":
      return {
        id: stage.name,
        title: "PM CANDIDATE BOARD READY",
        detail: count(n(p.candidates), "candidates sent forward by the backend."),
        kind: "market",
      };
    case "pm_reading":
      return {
        id: stage.name,
        title: "PM DELIBERATING",
        detail: "Provider output lights the securities it mentions as new text arrives.",
        kind: "pm",
      };
    case "pm_decided":
      return {
        id: stage.name,
        title: "PM RESPONSE RECEIVED",
        detail: "The backend is validating the response. Results remain hidden until completion.",
        kind: "pm",
      };
    case "done":
      return {
        id: stage.name,
        title: "ANALYSIS COMPLETE",
        detail: "The backend reported completion.",
        kind: "status",
      };
    case "failed":
      return {
        id: stage.name,
        title: "ANALYSIS FAILED",
        detail: text(p.error) ?? "The backend reported that this run failed.",
        kind: "status",
      };
    default:
      return {
        id: stage.name,
        title: stage.name.replace(/_/g, " ").toUpperCase(),
        detail: "Backend event received.",
        kind: "status",
      };
  }
}

/** The visual candidate board comes only from a candidate list embedded in
 * this run's progress document. It never falls back to a previous watchlist. */
export function runCandidates(stages: AnalyzeStage[]): RunCandidate[] {
  const scored = [...stages].reverse().find((stage) => stage.name === "scored");
  const discovery = [...stages].reverse().find((stage) => stage.name === "scan_scored");
  const source = scored ? scored.payload?.cast : discovery?.payload?.candidate_symbols;
  if (!Array.isArray(source)) return [];

  const seen = new Set<string>();
  const result: RunCandidate[] = [];
  for (const raw of source) {
    if (!raw || typeof raw !== "object") continue;
    const row = raw as Record<string, unknown>;
    const ticker = text(row.t ?? row.ticker)?.toUpperCase();
    if (!ticker || seen.has(ticker)) continue;
    seen.add(ticker);
    result.push({ ticker, score: n(row.s ?? row.score) ?? 0, sector: text(row.sec ?? row.sector) ?? "" });
  }
  return result;
}
