/** Talk First: the words and the plan editing shared by the Classic drawer
 *  (TalkPanel, PlanCard) and the Liquid Metal window (TalkWindow). Pure
 *  functions only, so both views say the same thing in every state. */

import type { PlanItem, PlanItems, TalkRecord } from "../lib/types";
import { planStamp } from "../review/planReview";

/* ── Names, times and money ─────────────────────────────────────────────── */

/** "claude-opus-4-8" → "Claude Opus 4.8"; anything else is shown as it is. */
export function modelName(id: string | null | undefined): string {
  const m = /^claude-(opus|sonnet|haiku|fable)-(\d+)(?:-(\d+))?$/.exec(id ?? "");
  if (!m) return id || "an unknown model";
  const family = m[1][0].toUpperCase() + m[1].slice(1);
  return `Claude ${family} ${m[2]}${m[3] ? `.${m[3]}` : ""}`;
}

export function asOfLine(asOf: string | null | undefined): string {
  return `Desk data as of ${planStamp(asOf)}.`;
}

const dollars = (n: number) => `$${(Math.round(n * 100) / 100).toFixed(2)}`;

/** The chat's spend against its ceiling, e.g. "$0.42 of the $3.00 limit used". */
export function usageLine(spentUsd: number, ceilingUsd: number): string {
  return `${dollars(spentUsd)} of the ${dollars(ceilingUsd)} limit used`;
}

export const NOTHING_TRADES = "Nothing here trades or changes settings. A plan you approve steers the next Analyze only.";
export const APPROVED_LINE = "Plan approved. It will steer the next Analyze.";
export const ANALYZE_BUSY_LINE = "Analyze is running. Approve now and the plan waits for the next run.";

/* ── Errors ─────────────────────────────────────────────────────────────── */

interface ErrLike {
  message?: string;
  status?: number;
}

/** The ceiling refusal, in the server's words, or null for any other error. */
export function ceilingMessage(err: unknown): string | null {
  const e = (err ?? {}) as ErrLike;
  return e.status === 409 && /limit/.test(e.message ?? "") ? e.message ?? null : null;
}

/** Any Talk First error in words. The server's answers are already sentences. */
export function talkErrorText(err: unknown): string {
  const e = (err ?? {}) as ErrLike;
  if (typeof e.status === "number") {
    if (e.status === 404) return "This chat is no longer on the server. Start a new chat.";
    return e.message || `The server answered ${e.status}.`;
  }
  return `The server could not be reached${e.message ? ` (${e.message})` : ""}.`;
}

/* ── The transcript ─────────────────────────────────────────────────────── */

export type TranscriptItem =
  | { kind: "you"; key: string; text: string }
  | { kind: "pm"; key: string; text: string; thinking: string; note: string | null }
  | { kind: "notice"; key: string; text: string; tone: "plain" | "warn" };

const reason = (r: TalkRecord) => r.stop_details?.category || "none";

function fallbackNote(r: TalkRecord): string | null {
  return r.fell_back ? `Answered by ${modelName(r.model)} after a fallback.` : null;
}

/** What the chat shows, oldest first. The frozen context and the PM's raw
 *  plan JSON are not shown; a drafted plan opens in the plan card instead. */
export function transcript(records: TalkRecord[]): TranscriptItem[] {
  const out: TranscriptItem[] = [];
  records.forEach((r, i) => {
    const key = `${i}:${r.type}`;
    if (r.type === "user") {
      if (r.kind === "make_plan") out.push({ kind: "notice", key, tone: "plain", text: "You asked the PM to make a plan." });
      else out.push({ kind: "you", key, text: r.text ?? "" });
    } else if (r.type === "assistant") {
      const refused = r.stop_reason === "refusal";
      if (r.kind === "make_plan") {
        if (refused) {
          out.push({ kind: "notice", key, tone: "warn", text: `The PM declined to make a plan. Reason given: ${reason(r)}.` });
        } else if (records[i + 1]?.type !== "plan_draft") {
          out.push({ kind: "notice", key, tone: "warn", text: "The PM's plan could not be used, so nothing was drafted." });
        }
        return;
      }
      const text = (r.text ?? "").trim();
      if (text) {
        const cut = r.stop_reason === "max_tokens" ? "The answer was cut off at the length limit." : null;
        const note = [fallbackNote(r), cut].filter(Boolean).join(" ") || null;
        out.push({ kind: "pm", key, text, thinking: (r.thinking_summary ?? "").trim(), note });
      }
      if (refused) {
        out.push({ kind: "notice", key: `${key}:refusal`, tone: "warn", text: `The PM declined to answer this. Reason given: ${reason(r)}.` });
      }
    } else if (r.type === "plan_draft") {
      const prev = records[i - 1];
      const fell = prev?.type === "assistant" && prev.fell_back;
      out.push({ kind: "notice", key, tone: "plain", text: fell ? `${modelName(r.model)} drafted the plan after a fallback.` : "The PM drafted a plan." });
    } else if (r.type === "error") {
      out.push({ kind: "notice", key, tone: "warn", text: `That did not go through: ${r.text || "no reason came back"}` });
    }
  });
  return out;
}

/** The newest plan draft in the chat, or null. */
export function latestDraft(records: TalkRecord[]): TalkRecord | null {
  for (let i = records.length - 1; i >= 0; i -= 1) {
    if (records[i].type === "plan_draft" && records[i].draft_id && records[i].draft) return records[i];
  }
  return null;
}

/* ── The PM's text: paragraphs, lists and bold, nothing else ────────────── */

export interface Span {
  text: string;
  bold: boolean;
}
export type Block = { kind: "p"; spans: Span[] } | { kind: "list"; items: Span[][] } | { kind: "h"; spans: Span[] };

export function spans(line: string): Span[] {
  const out: Span[] = [];
  const parts = line.split(/\*\*(.+?)\*\*/g);
  parts.forEach((p, i) => {
    if (p) out.push({ text: p, bold: i % 2 === 1 });
  });
  return out;
}

const LIST_ITEM = /^\s*(?:[-*•]|\d+[.)])\s+/;

/** Splits the PM's answer into blocks to render as elements (never as HTML). */
export function pmBlocks(text: string): Block[] {
  const blocks: Block[] = [];
  for (const chunk of text.replace(/\r/g, "").split(/\n\s*\n/)) {
    const lines = chunk.split("\n").filter((l) => l.trim());
    let para: string[] = [];
    let list: Span[][] = [];
    const flushPara = () => {
      if (para.length) blocks.push({ kind: "p", spans: spans(para.join(" ")) });
      para = [];
    };
    const flushList = () => {
      if (list.length) blocks.push({ kind: "list", items: list });
      list = [];
    };
    for (const raw of lines) {
      const line = raw.trim();
      if (/^#{1,6}\s+/.test(line)) {
        flushPara();
        flushList();
        blocks.push({ kind: "h", spans: spans(line.replace(/^#{1,6}\s+/, "")) });
      } else if (LIST_ITEM.test(raw)) {
        flushPara();
        list.push(spans(raw.replace(LIST_ITEM, "")));
      } else if (list.length && /^\s{2,}/.test(raw)) {
        list[list.length - 1].push({ text: ` ${line}`, bold: false });
      } else {
        flushList();
        para.push(line);
      }
    }
    flushPara();
    flushList();
  }
  return blocks;
}

/* ── The plan card ──────────────────────────────────────────────────────── */

export const MAX_ITEMS = 12;
export const MAX_ITEM_CHARS = 400;
export const MAX_NOTES_CHARS = 2000;
export const MAX_TICKERS_PER_ITEM = 10;
const TICKER = /^[A-Z][A-Z0-9.-]{0,9}$/;

export interface EditableItem {
  text: string;
  /** As typed: tickers separated by commas or spaces. */
  tickers: string;
}
export interface EditablePlan {
  limits: EditableItem[];
  goals: EditableItem[];
  notes: string;
}

const toEditable = (items: PlanItem[] | undefined): EditableItem[] =>
  (items ?? []).map((it) => ({ text: it.text, tickers: (it.tickers ?? []).join(", ") }));

export function editablePlan(draft: PlanItems): EditablePlan {
  return { limits: toEditable(draft.limits), goals: toEditable(draft.goals), notes: draft.notes ?? "" };
}

export function parseTickers(typed: string): string[] {
  const out: string[] = [];
  for (const t of typed.split(/[\s,]+/)) {
    const sym = t.trim().toUpperCase();
    if (sym && !out.includes(sym)) out.push(sym);
  }
  return out;
}

const isBlank = (it: EditableItem) => !it.text.trim() && !it.tickers.trim();

/** What approval sends. Rows left wholly blank are dropped. */
export function planFromEditable(e: EditablePlan): PlanItems {
  const items = (list: EditableItem[]) =>
    list.filter((it) => !isBlank(it)).map((it) => ({ text: it.text.trim(), tickers: parseTickers(it.tickers) }));
  return { limits: items(e.limits), goals: items(e.goals), notes: e.notes.trim() };
}

const num = (n: number) => n.toLocaleString("en-US");

/** The same rules as talk_plan.validate_items, in words, so Approve is only
 *  offered for a plan the server will accept. */
export function planErrors(e: EditablePlan): string[] {
  const errors: string[] = [];
  const check = (list: EditableItem[], word: "Limit" | "Goal") => {
    const kept = list.filter((it) => !isBlank(it));
    if (kept.length > MAX_ITEMS) errors.push(`At most ${MAX_ITEMS} ${word.toLowerCase()}s; this plan has ${kept.length}.`);
    kept.forEach((it, idx) => {
      const n = `${word} ${idx + 1}`;
      const text = it.text.trim();
      if (!text) errors.push(`${n} has tickers but no text.`);
      else if (text.length > MAX_ITEM_CHARS) errors.push(`${n} is ${num(text.length)} characters; at most ${MAX_ITEM_CHARS}.`);
      const tickers = parseTickers(it.tickers);
      const bad = tickers.filter((t) => !TICKER.test(t));
      if (bad.length) errors.push(`${n}: ${bad.map((t) => `“${t}”`).join(", ")} ${bad.length === 1 ? "is not a ticker" : "are not tickers"}.`);
      if (tickers.length > MAX_TICKERS_PER_ITEM) errors.push(`${n} names ${tickers.length} tickers; at most ${MAX_TICKERS_PER_ITEM}.`);
    });
  };
  check(e.limits, "Limit");
  check(e.goals, "Goal");
  const notes = e.notes.trim();
  if (notes.length > MAX_NOTES_CHARS) errors.push(`The notes are ${num(notes.length)} characters; at most ${num(MAX_NOTES_CHARS)}.`);
  const plan = planFromEditable(e);
  if (!plan.limits.length && !plan.goals.length && !plan.notes) errors.push("A plan needs at least one limit, one goal or some notes.");
  return errors;
}

export type PlanList = "limits" | "goals";

export function setItem(e: EditablePlan, list: PlanList, idx: number, patch: Partial<EditableItem>): EditablePlan {
  return { ...e, [list]: e[list].map((it, i) => (i === idx ? { ...it, ...patch } : it)) };
}

export function addItem(e: EditablePlan, list: PlanList): EditablePlan {
  return { ...e, [list]: [...e[list], { text: "", tickers: "" }] };
}

export function removeItem(e: EditablePlan, list: PlanList, idx: number): EditablePlan {
  return { ...e, [list]: e[list].filter((_, i) => i !== idx) };
}

/** Approve and Analyze: the plan is approved first, and Analyze starts only
 *  if the approval succeeded. */
export async function approveThenAnalyze(approve: () => Promise<unknown>, launch: () => void): Promise<void> {
  await approve();
  launch();
}

/* ── The last chat per desk, so a reload reopens it ─────────────────────── */

const chatKey = (pid: string) => `mcr.talk.chat.${pid}`;

export function storedChat(pid: string): string | null {
  try {
    const v = window.sessionStorage.getItem(chatKey(pid));
    return v && /^[0-9a-f]{32}$/.test(v) ? v : null;
  } catch (err) {
    console.warn("Talk First: the last chat could not be read from this tab", err);
    return null;
  }
}

export function storeChat(pid: string, chatId: string | null): void {
  try {
    if (chatId) window.sessionStorage.setItem(chatKey(pid), chatId);
    else window.sessionStorage.removeItem(chatKey(pid));
  } catch (err) {
    console.warn("Talk First: the chat could not be remembered in this tab", err);
  }
}
