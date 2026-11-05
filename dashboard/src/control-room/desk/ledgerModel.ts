/** How the holdings ledger sorts. Shared by the desktop ledger and the phone table. */

import type { Position } from "../../lib/types";

export type LedgerKey = "pos" | "val" | "reg" | "ah" | "open" | "stop" | "held";
export interface LedgerSort {
  key: LedgerKey;
  dir: 1 | -1;
}

export const DEFAULT_SORT: LedgerSort = { key: "val", dir: -1 };
const STORAGE_KEY = "mcr-ledger-sort";

/** The direction a column starts in: names A to Z, nearest stop first, everything else high first. */
const NATURAL: Record<LedgerKey, 1 | -1> = { pos: 1, val: -1, reg: -1, ah: -1, open: -1, stop: 1, held: -1 };

export function nextSort(cur: LedgerSort, key: LedgerKey): LedgerSort {
  if (cur.key === key) return { key, dir: cur.dir === 1 ? -1 : 1 };
  return { key, dir: NATURAL[key] };
}

function daysHeld(entry: string | undefined): number | null {
  const at = entry ? new Date(`${entry.slice(0, 10)}T12:00:00`).getTime() : NaN;
  return Number.isFinite(at) ? -at : null;
}

function valueOf(p: Position, key: LedgerKey): number | string | null {
  switch (key) {
    case "pos":
      return p.ticker;
    case "val":
      return p.market_value ?? null;
    case "reg":
      return p.regular_session_change_pct ?? p.day_change_pct ?? null;
    case "ah":
      return p.extended_hours_change_pct ?? null;
    case "open":
      return p.unrealized_pnl_pct ?? null;
    case "stop":
      return p.stop_distance_pct ?? null;
    case "held":
      return daysHeld(p.entry_date);
  }
}

/** A row with no number, or whose quote failed, goes last whichever way the column runs. */
export function sortRows(rows: Position[], s: LedgerSort, badQuote?: (p: Position) => boolean): Position[] {
  const rank = (p: Position) => {
    const moving = s.key === "reg" || s.key === "ah";
    if (moving && badQuote?.(p)) return 2;
    return valueOf(p, s.key) == null ? 1 : 0;
  };
  return [...rows].sort((a, b) => {
    const ra = rank(a),
      rb = rank(b);
    if (ra !== rb) return ra - rb;
    const x = valueOf(a, s.key),
      y = valueOf(b, s.key);
    if (x != null && y != null && x !== y) return (x < y ? -1 : 1) * s.dir;
    return a.ticker < b.ticker ? -1 : a.ticker > b.ticker ? 1 : 0;
  });
}

export function loadSort(): LedgerSort {
  try {
    const raw = JSON.parse(localStorage.getItem(STORAGE_KEY) ?? "null");
    if (raw && raw.key in NATURAL && (raw.dir === 1 || raw.dir === -1)) return { key: raw.key, dir: raw.dir };
  } catch {
    // Storage blocked or a bad value: use the default sort.
  }
  return DEFAULT_SORT;
}

export function saveSort(s: LedgerSort): void {
  try {
    localStorage.setItem(STORAGE_KEY, JSON.stringify(s));
  } catch {
    // Storage blocked: the sort just won't be remembered.
  }
}
