// What the Learning view shows for each lesson (scripts/lesson_decisions.py).
export type LessonStatus = "approved" | "promoted" | "lapsed" | "not_approved" | "retired";

export interface Lesson {
  id: string;
  claim: string;
  status: LessonStatus;
  regime: string | null;
  sample_size: number | null;
  win_rate: number | null;
  checked_against_ledger: boolean;
  first_seen: string | null;
  earlier_dna: boolean;
  retirement_proposed: boolean;
}

export interface LessonsView {
  memory_enabled: boolean;
  reach_pm: number;
  lessons: Lesson[];
}

export const STATUS_LABEL: Record<LessonStatus, string> = {
  approved: "Approved",
  promoted: "Promoted",
  lapsed: "Approval Lapsed",
  not_approved: "Not Approved",
  retired: "Retired",
};

// The wording the operator reads is the lesson's identity for display: two records of the
// same desk with the same text (ignoring case, spacing and end punctuation) and the same
// regime (and DNA generation) are one lesson to look at. Anything looser than this is NOT merged.
export function normalizeClaim(claim: string): string {
  return claim.normalize("NFKC").toLowerCase().replace(/\s+/g, " ").replace(/^[\s.!?;:,]+|[\s.!?;:,]+$/g, "");
}

// A lesson row as shown. `copies` counts the records that share this wording on the desk,
// including the one shown. Display only: every record stays stored and decided on its own.
export interface LessonRow extends Lesson {
  copies: number;
  approved_copies: number;
}

/**
 * Collapse same-wording records into one row for display. The row IS its first record in the
 * order given (the API sorts approved first, then best evidence), so Approve and Demote still
 * send that one record's id and change that one record only. The other copies are never
 * touched; if more than one copy is approved the row says so, and Demote takes them one click each.
 */
export function mergeLessons(lessons: Lesson[]): LessonRow[] {
  const rows = new Map<string, LessonRow>();
  for (const lesson of lessons) {
    // Earlier-DNA records never merge with current ones: their approval lapses, so Approve on
    // a merged row must not land on the stale copy.
    const key = `${lesson.earlier_dna ? "old" : "cur"}|${lesson.regime ?? ""}|${normalizeClaim(lesson.claim)}`;
    const row = rows.get(key);
    if (!row) {
      // A record with no wording cannot be called a duplicate of anything.
      rows.set(lesson.claim.trim() ? key : `${key}#${lesson.id}`, { ...lesson, copies: 1, approved_copies: lesson.status === "approved" ? 1 : 0 });
    } else {
      row.copies += 1;
      if (lesson.status === "approved") row.approved_copies += 1;
    }
  }
  return [...rows.values()];
}

/** How many of the displayed lessons reach the PM (approved here, or promoted by evidence). */
export function reachCount(rows: LessonRow[]): number {
  return rows.filter((row) => row.status === "approved" || row.status === "promoted").length;
}

function tradeCount(lesson: Lesson): string | null {
  const n = lesson.sample_size;
  if (n == null || !Number.isInteger(n) || n <= 0) return null; // No count recorded: say nothing.
  const trades = `${n} ${n === 1 ? "Trade" : "Trades"}`;
  // Counted from this desk's closed trades only when the numbers were checked against them;
  // otherwise it is the number the model wrote down, and the row says so.
  const lead = lesson.checked_against_ledger ? "Based On" : "Model Says";
  const won = lesson.win_rate != null && Number.isFinite(lesson.win_rate) ? `, ${Math.round(lesson.win_rate * 100)}% Won` : "";
  return `${lead} ${trades}${won}`;
}

export function lessonFacts(lesson: Lesson & Partial<Pick<LessonRow, "copies" | "approved_copies">>): string[] {
  const facts: string[] = [];
  const count = tradeCount(lesson);
  if (count) facts.push(count);
  facts.push(lesson.checked_against_ledger ? "Numbers Checked Against Trades" : "Numbers Not Checked");
  if (lesson.earlier_dna) facts.push("Written Under An Earlier DNA");
  if (lesson.retirement_proposed) facts.push("The Model Suggests Retiring It");
  if ((lesson.copies ?? 1) > 1) {
    const approved = (lesson.approved_copies ?? 0) > 1 ? `, ${lesson.approved_copies} Approved` : "";
    facts.push(`Same Wording Recorded ${lesson.copies} Times${approved}`);
  }
  if (lesson.first_seen) facts.push(`From ${lesson.first_seen.slice(0, 10)}`);
  return facts;
}

// What the one button on a row does. Promoted and retired lessons have none here.
export function lessonAction(lesson: Lesson): { decision: "approve" | "demote"; label: string } | null {
  if (lesson.status === "approved") return { decision: "demote", label: "Demote" };
  if (lesson.status === "lapsed") return { decision: "approve", label: "Approve Again" };
  if (lesson.status === "not_approved") return { decision: "approve", label: "Approve" };
  return null;
}
