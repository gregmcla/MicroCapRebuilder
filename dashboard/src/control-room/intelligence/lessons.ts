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

export function lessonFacts(lesson: Lesson): string[] {
  const facts: string[] = [];
  if (lesson.sample_size != null) {
    const trades = `${lesson.sample_size} ${lesson.sample_size === 1 ? "Trade" : "Trades"}`;
    facts.push(lesson.win_rate != null ? `${trades}, ${Math.round(lesson.win_rate * 100)}% Won` : trades);
  }
  facts.push(lesson.checked_against_ledger ? "Numbers Checked Against Trades" : "Numbers Not Checked");
  if (lesson.earlier_dna) facts.push("Written Under An Earlier DNA");
  if (lesson.retirement_proposed) facts.push("The Model Suggests Retiring It");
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
