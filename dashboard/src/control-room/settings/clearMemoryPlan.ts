// What the Clear Memory panel says, kept apart from the component so every
// state's wording can be read and tested in one place.

export interface MemorySummary {
  has_journal: boolean;
  journal_versions: number;
  write_ups_owed: number;
  proposal_notes: number;
  lessons: number;
  lessons_approved: number;
  history_hidden_before: string | null;
  last_cleared_at: string | null;
}

export interface ClearMemoryChoice {
  notes: boolean;
  lessons: boolean;
  history: boolean;
}

export interface ClearMemoryResult {
  cleared_at: string;
  options: ClearMemoryChoice;
  counts: {
    journal_versions?: number;
    write_ups?: number;
    proposal_notes?: number;
    lessons?: number;
    lessons_approved?: number;
  };
  archive: string | null;
  history_hidden_before: string | null;
}

export type ClearMemoryOption = keyof ClearMemoryChoice;

export const ALWAYS_KEPT =
  "Always kept: trades, positions, daily values, the evaluation record, Strategy DNA and settings.";

const plural = (n: number, one: string, many = `${one}s`) => `${n.toLocaleString()} ${n === 1 ? one : many}`;

export const OPTIONS: { id: ClearMemoryOption; label: string; detail: string; consequence: string }[] = [
  {
    id: "notes",
    label: "The PM’s Notes",
    detail:
      "Its journal, the journal’s past versions, write-ups it still owes, and its notes on " +
      "proposals waiting for approval. Those proposals stay, and approving one still records what filled.",
    consequence: "The PM starts its next Analyze with an empty journal and writes a new one.",
  },
  {
    id: "lessons",
    label: "Lessons",
    detail:
      "Every lesson on this desk, approved or not. Only approved lessons reach Analyze; " +
      "the others shape the lessons it writes next.",
    consequence:
      "Every lesson on this desk is cleared, including approved ones. The evaluation record keeps its history.",
  },
  {
    id: "history",
    label: "Older Trades, Rejections And Performance",
    detail:
      "Hides everything from before today from the PM: closed trades and its reasons for them, " +
      "rejections, recent sales, returns and learned weights. The records don’t change. " +
      "Trades and rejections from today on show as normal; returns and learned weights stay hidden.",
    consequence: "The PM stops seeing trades, rejections, returns and learned weights from before today.",
  },
];

/** What is there to clear for one option, in plain words. Empty until the summary loads. */
export function optionCount(option: ClearMemoryOption, summary: MemorySummary | undefined): string {
  if (!summary) return "";
  if (option === "history") {
    return summary.history_hidden_before
      ? `Already hidden from before ${formatDay(summary.history_hidden_before)}.`
      : "";
  }
  if (option === "lessons") {
    if (!summary.lessons) return "No lessons to clear.";
    const count = plural(summary.lessons, "lesson");
    return summary.lessons_approved
      ? `${count} to clear, including ${summary.lessons_approved.toLocaleString()} approved. ` +
          "Approved lessons can reach Analyze, and clearing them stops that."
      : `${count} to clear. None are approved, so none reach Analyze today.`;
  }
  const parts = [
    summary.has_journal ? "A journal" : "",
    summary.journal_versions ? plural(summary.journal_versions, "past version") : "",
    summary.write_ups_owed ? plural(summary.write_ups_owed, "write-up") + " owed" : "",
    summary.proposal_notes ? plural(summary.proposal_notes, "note") + " on waiting proposals" : "",
  ].filter(Boolean);
  return parts.length ? `${parts.join(", ")}.` : "No notes to clear.";
}

export function chosen(choice: ClearMemoryChoice) {
  return OPTIONS.filter((option) => choice[option.id]);
}

/** One sentence per thing that actually happened, for the result step. */
export function resultLines(result: ClearMemoryResult): string[] {
  const { counts, options } = result;
  const lines: string[] = [];
  if (options.notes) {
    const owed = counts.write_ups ? `, ${plural(counts.write_ups, "write-up")} owed` : "";
    const waiting = counts.proposal_notes ? `, ${plural(counts.proposal_notes, "note")} on waiting proposals` : "";
    lines.push(`Notes cleared: ${plural(counts.journal_versions ?? 0, "journal version")}${owed}${waiting}.`);
  }
  if (options.lessons) {
    const approved = counts.lessons_approved ? `, including ${counts.lessons_approved.toLocaleString()} approved` : "";
    lines.push(`${plural(counts.lessons ?? 0, "lesson")} cleared${approved}.`);
  }
  if (options.history && result.history_hidden_before) {
    lines.push(`The PM no longer sees anything from before ${formatDay(result.history_hidden_before)}.`);
  }
  return lines;
}

export function formatDay(value: string): string {
  const day = /^\d{4}-\d{2}-\d{2}$/.test(value) ? `${value}T12:00:00` : value;
  const parsed = new Date(day);
  if (Number.isNaN(parsed.getTime())) return value;
  return parsed.toLocaleDateString("en-US", { month: "short", day: "numeric", year: "numeric" });
}
