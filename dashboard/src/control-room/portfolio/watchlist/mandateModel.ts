/** The Mandate gate's words and orderings, shared by both views (Classic panel,
 *  Liquid Metal section). Pure: every sentence the operator reads is built here. */
import type { MandateAction } from "../../lib/hooks";
import type { MandateDoc, MandateEstimate, MandateRow } from "../../lib/types";

const MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];

/** "2026-12-18T09:00:00" → "Dec 18". Read from the text, so no time zone moves the day. */
export function shortDate(iso: string | null | undefined): string | null {
  const m = /^(\d{4})-(\d{2})-(\d{2})/.exec(iso ?? "");
  if (!m) return null;
  const month = MONTHS[Number(m[2]) - 1];
  return month ? `${month} ${Number(m[3])}` : null;
}

const dollars = (n: number) => `$${n.toFixed(2)}`;

export const GATE_OFF_LINE =
  "The mandate gate is off for this desk. Turn it on in Settings to keep companies outside the DNA off this watchlist.";
export const HELD_FLAG = "held, judged out";

export function summaryLine(doc: MandateDoc): string {
  const saved = shortDate(doc.dna_saved_at);
  const { counts } = doc;
  let line =
    `Judged against this desk's DNA${saved ? ` (saved ${saved})` : ""}: ` +
    `${counts.in} in, ${counts.borderline} borderline, ${counts.out} out, ${counts.waiting} waiting.`;
  const pass = doc.pass;
  if (pass?.status === "complete") {
    const when = shortDate(pass.finished_at);
    if (when) line += ` Last full pass ${when}, ${dollars(pass.cost_usd ?? 0)}.`;
  }
  return line;
}

/** The lines under the summary, most urgent first. Empty when there is nothing to say. */
export function stateLines(doc: MandateDoc): string[] {
  const lines: string[] = [];
  if (doc.mode === "off") lines.push(GATE_OFF_LINE);
  if (doc.mode === "shadow") {
    lines.push("The mandate gate is in shadow mode: it judges companies but doesn't change the watchlist.");
  }
  const pass = doc.pass;
  if (pass?.status === "running") {
    lines.push(`Judging ${pass.done ?? 0} of ${pass.total ?? 0} companies against the DNA…`);
  } else if (pass?.status === "interrupted") {
    lines.push("The last full pass stopped before it finished. Run it again to judge the rest.");
  } else if (pass?.status === "error") {
    lines.push(`The last full pass failed: ${pass.error || "no reason was recorded."}`);
  }
  const scan = doc.last_scan;
  if (doc.mode !== "off" && scan?.status === "blocked" && scan.reason) {
    const reason = scan.reason.replace(/^mandate gate:\s*/i, "").replace(/\.+$/, "");
    // The gate ends its reason with what it did to the board; the sentence already says it.
    if (/;\s*no board built yet$/i.test(reason)) {
      lines.push(`No board has been built yet: ${reason.replace(/;\s*no board built yet$/i, "")}.`);
    } else {
      lines.push(`Board kept at the last scan: ${reason.replace(/;\s*board kept$/i, "")}.`);
    }
  }
  if (doc.mode !== "off" && scan && scan.failed > 0) {
    lines.push(`${scan.failed} couldn't be judged at the last scan and will be tried again.`);
  }
  if (doc.verdict_error) {
    lines.push("The saved verdicts couldn't be read and were set aside. A full pass judges every company again.");
  }
  if (doc.rows_error) lines.push(`The company list couldn't be built: ${doc.rows_error}`);
  return lines;
}

const byScoreDesc = (a: MandateRow, b: MandateRow) =>
  (b.score ?? -Infinity) - (a.score ?? -Infinity) || a.ticker.localeCompare(b.ticker);

/** Judged out, the names the interview itself named first, then best score first. */
export function excludedRows(doc: MandateDoc): MandateRow[] {
  return doc.rows
    .filter((r) => r.status === "out")
    .sort((a, b) => Number(b.named_at_creation) - Number(a.named_at_creation) || byScoreDesc(a, b));
}

export function borderlineRows(doc: MandateDoc): MandateRow[] {
  return doc.rows.filter((r) => r.verdict === "borderline" && !r.override).sort(byScoreDesc);
}

/** Names with an override of yours or a pin; the ones set under an earlier DNA first. */
export function overrideRows(doc: MandateDoc): MandateRow[] {
  return doc.rows
    .filter((r) => r.override || r.pinned)
    .sort(
      (a, b) =>
        Number(b.override_predates_dna) - Number(a.override_predates_dna) ||
        a.ticker.localeCompare(b.ticker),
    );
}

/** The reason column: the verdict's reason, or the override when only an override put it here. */
export function reasonText(row: MandateRow): string {
  if (row.reason) return row.reason;
  return row.override ? `Counted as ${row.override.action} by your override.` : "";
}

export function heldFlag(row: MandateRow): string | null {
  return row.held && row.status === "out" ? HELD_FLAG : null;
}

export function searchAnswer(doc: MandateDoc, query: string): string {
  const t = query.trim().toUpperCase();
  if (!t) return "";
  const row = doc.rows.find((r) => r.ticker.toUpperCase() === t);
  if (!row) {
    return `${t} isn't among this desk's scored companies, so the gate can't help. The universe settings decide that.`;
  }
  const verdict = row.verdict ?? (row.pinned ? "pinned" : (row.override?.action ?? "unjudged"));
  let answer: string;
  if (row.status === "out") {
    answer = row.reason ? `${t} was judged out: ${row.reason}` : `${t} is out.`;
  } else if (row.status === "on_board") {
    answer = `${t} is on the watchlist (${verdict}).`;
  } else if (row.status === "eligible_below_cutoff") {
    answer =
      row.rank != null
        ? `${t} fits the DNA (${verdict}) but ranks ${row.rank}, below the watchlist's cutoff.`
        : `${t} fits the DNA (${verdict}) but didn't make the watchlist's cutoff.`;
  } else if (row.on_board) {
    answer = `${t} is on the watchlist (${verdict}).`;
  } else {
    answer = `${t} is waiting to be judged.`;
  }
  if (row.override) answer += ` Your override counts it as ${row.override.action}.`;
  return answer;
}

export function passConfirmText(estimate: MandateEstimate): string {
  return `Judge ${estimate.names} companies in ${estimate.requests} requests, about ${dollars(estimate.est_usd)}. Start?`;
}

/** True while the panel has nothing but the gate-off line to show. */
export function isBareOff(doc: MandateDoc): boolean {
  return doc.mode === "off" && doc.rows.length === 0;
}

/** How many rows of a long list show before "Show all". */
export const ROWS_AT_FIRST = 100;

export type MandateList = "excluded" | "borderline" | "overrides";

export interface RowAction {
  label: string;
  action: MandateAction;
}

/** The buttons on a row of each list; the same words and calls in both views. */
export function rowActions(list: MandateList, row: MandateRow): RowAction[] {
  const t = row.ticker;
  if (list === "excluded") {
    return [
      { label: "Count as in", action: { kind: "override", ticker: t, action: "in" } },
      { label: "Always on board", action: { kind: "pin", ticker: t } },
      { label: "Judge again", action: { kind: "judge", ticker: t } },
    ];
  }
  if (list === "borderline") {
    return [
      { label: "Count as out", action: { kind: "override", ticker: t, action: "out" } },
      { label: "Always on board", action: { kind: "pin", ticker: t } },
    ];
  }
  const out: RowAction[] = [];
  if (row.override) out.push({ label: "Clear my override", action: { kind: "override", ticker: t, action: "clear" } });
  if (row.pinned) out.push({ label: "Remove pin", action: { kind: "unpin", ticker: t } });
  return out;
}

/** What an override row says about itself: "Counted as in", "Pinned", plus the earlier-DNA note. */
export function overrideNote(row: MandateRow): string {
  const parts: string[] = [];
  if (row.override) parts.push(`Counted as ${row.override.action}`);
  if (row.pinned) parts.push("Always on board");
  if (row.override_predates_dna) parts.push("set under an earlier DNA");
  return parts.join(", ");
}

export const EMPTY_EXCLUDED = "No company has been judged out yet.";
export const EMPTY_BORDERLINE = "No borderline companies.";
export const EMPTY_OVERRIDES = "You have no overrides or pins.";

export function pinnedStillCoreText(ticker: string): string {
  return `${ticker}'s pin is removed, but the watchlist still lists it as a core name.`;
}
