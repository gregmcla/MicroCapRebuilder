/** Mission tracker: return-target sprints (scripts/mission.py, GET /api/{id}/mission).
 *  Every word both desk views show comes from missionModel, so Classic and the new
 *  view can never say different things about the same sprint. */

import { usd } from "./format";

export type SprintStatus = "running" | "won" | "failed";
export type MissionStatus = "off" | "no_ledger" | SprintStatus | "unavailable";

export interface MissionSprint {
  n: number;
  started_at: string;
  start_equity: number;
  target_equity: number;
  floor_equity: number;
  status: SprintStatus;
  hit_at: string | null;
  hit_equity: number | null;
  hit_source?: string | null;
  closed_at: string | null;
  closed_by?: string;
  sessions: number;
  days: number;
  progress_pct?: number | null;
  capital_moved?: number;
}

export interface MissionView {
  enabled: boolean;
  status: MissionStatus;
  settings?: { target_pct: number; floor_pct: number; on_target: string; on_floor: string };
  equity?: number | null;
  positions?: number;
  can_restart?: boolean;
  awaiting_rearm?: boolean;
  current?: MissionSprint | null;
  history?: MissionSprint[];
  error?: string;
}

export interface MissionBar {
  /** Positions along the floor-to-target scale, 0-100. */
  startAt: number;
  equityAt: number | null;
  floor: number;
  start: number;
  target: number;
  equity: number | null;
  /** Equity sits above the start (gain) or below it (loss). */
  direction: "up" | "down" | "flat";
}

export interface MissionModel {
  status: Exclude<MissionStatus, "off">;
  /** "Sprint N"; empty when the mission is unavailable. */
  title: string;
  headline: string;
  note: string;
  detail: string | null;
  bar: MissionBar | null;
  facts: { label: string; value: string }[];
  history: { key: string; text: string }[];
  canRestart: boolean;
  restartPrompt: string;
}

const plural = (n: number, word: string) => `${n.toLocaleString("en-US")} ${word}${n === 1 ? "" : "s"}`;

export function missionDay(stamp: string | null | undefined): string {
  if (!stamp) return "";
  const parsed = new Date(stamp.length <= 10 ? `${stamp}T12:00:00` : stamp);
  if (Number.isNaN(parsed.getTime())) return stamp.slice(0, 10);
  return parsed.toLocaleDateString("en-US", { month: "short", day: "numeric" });
}

const clamp = (v: number) => Math.max(0, Math.min(100, v));

function barFor(s: MissionSprint, equity: number | null): MissionBar {
  const span = s.target_equity - s.floor_equity || 1;
  const at = (v: number) => clamp(((v - s.floor_equity) / span) * 100);
  const counted = equity == null ? null : equity - (s.capital_moved ?? 0);
  return {
    startAt: at(s.start_equity),
    equityAt: counted == null ? null : at(counted),
    floor: s.floor_equity,
    start: s.start_equity,
    target: s.target_equity,
    equity,
    direction: counted == null || counted === s.start_equity ? "flat" : counted > s.start_equity ? "up" : "down",
  };
}

function historyText(s: MissionSprint): string {
  const span = `${missionDay(s.started_at)} to ${missionDay(s.hit_at)}`;
  const word = s.status === "won" ? "won" : "failed";
  return `Sprint ${s.n} ${word} in ${plural(s.sessions, "session")} (${span}): ${usd(s.start_equity)} to ${usd(s.hit_equity ?? 0)}`;
}

function runningHeadline(s: MissionSprint, equity: number | null): string {
  if (equity == null || s.progress_pct == null) return "Equity unknown";
  if (s.progress_pct >= 0) return `${Math.round(s.progress_pct)}% of the way to the target`;
  const counted = equity - (s.capital_moved ?? 0);
  const down = ((s.start_equity - counted) / (s.start_equity - s.floor_equity || 1)) * 100;
  return `${Math.round(down)}% of the way down to the floor`;
}

function wonNote(s: MissionSprint, view: MissionView): string {
  const hit = `Sprint ${s.n} reached its target on ${missionDay(s.hit_at)} at ${usd(s.hit_equity ?? 0)}.`;
  const left = view.positions ?? 0;
  const rearm = view.settings?.on_target !== "stop";
  if (left > 0) {
    const next = rearm
      ? `Sprint ${s.n + 1} starts at the first Analyze after the book is flat.`
      : "Then the mission waits for you to start the next sprint.";
    return `${hit} The desk sells every position and buys nothing. ${plural(left, "position")} left to sell. ${next}`;
  }
  return rearm
    ? `${hit} The book is flat. Sprint ${s.n + 1} starts at the next Analyze.`
    : `${hit} The book is flat. Start sprint ${s.n + 1} when you are ready.`;
}

function failedNote(s: MissionSprint, view: MissionView): string {
  const left = view.positions ?? 0;
  const base = `Sprint ${s.n} fell to its floor on ${missionDay(s.hit_at)} at ${usd(s.hit_equity ?? 0)}. The mission is stopped: the desk sells every position and buys nothing until you restart it.`;
  return left > 0 ? `${base} ${plural(left, "position")} left to sell.` : base;
}

export function missionModel(view: MissionView | undefined | null): MissionModel | null {
  if (!view || !view.enabled || view.status === "off") return null;
  const targetPct = view.settings?.target_pct ?? 15;
  const floorPct = view.settings?.floor_pct ?? 10;
  const equity = view.equity ?? null;
  const s = view.current ?? null;
  const empty = { facts: [], history: [], bar: null, canRestart: false, restartPrompt: "", detail: null };

  if (view.status === "unavailable" || !s) {
    return {
      ...empty,
      status: "unavailable",
      title: "",
      headline: "Mission unavailable",
      note: "The mission record could not be read. Analyze makes no sprint changes and proposes no buys until it is fixed.",
      detail: view.error ?? null,
    };
  }

  const facts = [
    { label: "Start", value: usd(s.start_equity) },
    { label: `Target +${targetPct}%`, value: usd(s.target_equity) },
    { label: `Floor −${floorPct}%`, value: usd(s.floor_equity) },
    { label: "Equity", value: equity == null ? "Unknown" : usd(equity) },
    { label: "Days", value: s.days.toLocaleString("en-US") },
    { label: "Sessions", value: s.sessions.toLocaleString("en-US") },
  ];
  const history = (view.history ?? []).map((h) => ({ key: `sprint-${h.n}`, text: historyText(h) }));
  const canRestart = !!view.can_restart && !view.awaiting_rearm;
  const restartPrompt = canRestart
    ? `Start sprint ${s.n + 1} at the desk's current equity${equity == null ? "" : `, about ${usd(equity)}`}. Its target is +${targetPct}% and its floor −${floorPct}% from there.`
    : "";
  const base = { facts, history, canRestart, restartPrompt, detail: null, bar: barFor(s, equity), title: `Sprint ${s.n}` };

  if (view.status === "no_ledger") {
    return {
      ...base,
      status: "no_ledger",
      bar: barFor(s, null),
      facts: facts.filter((f) => f.label !== "Days" && f.label !== "Sessions"),
      headline: "Starts at the next Analyze",
      note: `Sprint 1 starts at the next Analyze from the desk's ${usd(s.start_equity)} starting capital, counted from ${missionDay(s.started_at)}: target ${usd(s.target_equity)}, floor ${usd(s.floor_equity)}.`,
    };
  }
  if (view.status === "won") {
    return { ...base, status: "won", headline: "Target reached", note: wonNote(s, view) };
  }
  if (view.status === "failed") {
    return { ...base, status: "failed", headline: "Floor reached, mission stopped", note: failedNote(s, view) };
  }
  let note = equity == null
    ? `Started ${missionDay(s.started_at)}.`
    : `Started ${missionDay(s.started_at)}. ${usd(Math.max(0, s.target_equity - (equity - (s.capital_moved ?? 0))))} to go to the target, ${usd(Math.max(0, equity - (s.capital_moved ?? 0) - s.floor_equity))} above the floor.`;
  if (s.capital_moved) {
    note += ` ${usd(Math.abs(s.capital_moved))} ${s.capital_moved > 0 ? "deposited" : "withdrawn"} during the sprint is left out of the count.`;
  }
  return { ...base, status: "running", headline: runningHeadline(s, equity), note };
}

/** What a desk page shows: the view when it loaded; "unavailable" when the read
 *  failed on a desk whose config turns the mission on; nothing otherwise. */
export function missionForDesk(
  view: MissionView | undefined,
  readFailed: boolean,
  config: Record<string, unknown> | undefined,
): MissionModel | null {
  if (view) return missionModel(view);
  const block = config?.mission as { enabled?: unknown } | undefined;
  if (readFailed && block?.enabled === true) {
    return missionModel({ enabled: true, status: "unavailable", error: "The mission could not be loaded." });
  }
  return null;
}
