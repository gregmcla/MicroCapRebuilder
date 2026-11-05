/** Labels and tones for the Today and after-hours figures. The numbers come
 *  from the API's `session` block; this only decides how they read. */

import type { SessionFigures, SessionStatus } from "../../lib/types";

const WEEKDAY = ["Sun", "Mon", "Tue", "Wed", "Thu", "Fri", "Sat"];

export function sessionLabel(f: SessionFigures): string {
  if (f.is_today || !f.session_date) return "Today";
  return WEEKDAY[new Date(`${f.session_date}T12:00:00`).getDay()] ?? "Today";
}

export function extendedLabel(f: SessionFigures): "After Hours" | "Pre-Market" | null {
  if (f.extended_kind === "after_hours") return "After Hours";
  if (f.extended_kind === "pre_market") return "Pre-Market";
  return null;
}

/** The colour follows the number as shown: a value that rounds to zero is neutral. */
export function moveTone(value: number, dp = 2): "pos" | "neg" | "flat" {
  const shown = Number(Math.abs(value).toFixed(dp));
  if (shown === 0) return "flat";
  return value > 0 ? "pos" : "neg";
}

/** The served block, or the same figures built from the older fields, so a
 *  stale browser tab or an older snapshot still reads correctly. */
export function sessionFiguresOf(input: {
  session?: SessionFigures;
  equity: number;
  regular: number;
  extended: number;
  status?: SessionStatus;
}): SessionFigures {
  if (input.session) return input.session;
  const { equity, regular, extended, status } = input;
  const kind = status === "after_hours" ? "after_hours" : status === "pre_market" ? "pre_market" : null;
  const ext = kind ? extended : 0;
  const regularBase = equity - regular - ext;
  const extendedBase = equity - ext;
  return {
    session_date: null,
    is_today: true,
    regular_pnl: regular,
    regular_pct: regularBase > 0 ? (regular / regularBase) * 100 : 0,
    extended_pnl: ext,
    extended_pct: extendedBase > 0 ? (ext / extendedBase) * 100 : 0,
    extended_kind: kind,
  };
}
