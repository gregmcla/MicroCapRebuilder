/** The approved, trimmed and rejected counts of one analysis cycle.
 *
 *  `modified` is accepted proposals cut to a smaller size, and `vetoed` is proposals the validator and the
 *  constraint engine dropped. Cycles recorded before 2026-12-20 wrote a fixed 0 for both, which a reader
 *  cannot tell from a real 0, so those read null ("not recorded") and never 0. */
export interface DecisionCountsSource {
  approved?: number;
  modified?: number;
  vetoed?: number;
  counts_recorded?: boolean;
  final_summary?: { approved?: number; modified?: number; vetoed?: number; counts_recorded?: boolean } | Record<string, unknown>;
}

export interface DecisionCounts {
  approved: number;
  modified: number | null;
  vetoed: number | null;
}

const num = (value: unknown): number | undefined => (typeof value === "number" && Number.isFinite(value) ? value : undefined);

export function decisionCounts(item: DecisionCountsSource): DecisionCounts {
  const fs = (item.final_summary ?? {}) as Record<string, unknown>;
  const recorded = item.counts_recorded ?? fs.counts_recorded === true;
  return {
    approved: item.approved ?? num(fs.approved) ?? 0,
    modified: recorded ? (item.modified ?? num(fs.modified) ?? 0) : null,
    vetoed: recorded ? (item.vetoed ?? num(fs.vetoed) ?? 0) : null,
  };
}

/** One plain sentence tail: "2 approved, 1 trimmed, 3 rejected" or, for an older cycle, what is known. */
export function decisionCountsText(counts: DecisionCounts): string {
  if (counts.modified == null || counts.vetoed == null) return `${counts.approved} approved (trimmed and rejected not recorded for this run)`;
  return `${counts.approved} approved, ${counts.modified} trimmed, ${counts.vetoed} rejected`;
}

const SUMMARY_LABELS: Record<string, string> = {
  total_proposed: "Proposed",
  approved: "Approved",
  modified: "Trimmed",
  vetoed: "Rejected",
  can_execute: "Can execute",
};

/** A trace's final summary as label and value pairs: plain words, no internal flag, and "Not recorded"
 *  in place of a 0 that an older cycle only wrote as a placeholder. */
export function summaryEntries(summary: Record<string, unknown> | undefined): Array<[string, string]> {
  const s = summary ?? {};
  const recorded = s.counts_recorded === true;
  return Object.entries(s)
    .filter(([key]) => key !== "counts_recorded")
    .map(([key, value]) => {
      const label = SUMMARY_LABELS[key] ?? key.replace(/_/g, " ").replace(/^./, (c) => c.toUpperCase());
      if ((key === "modified" || key === "vetoed") && !recorded) return [label, "Not recorded"] as [string, string];
      if (typeof value === "boolean") return [label, value ? "Yes" : "No"] as [string, string];
      return [label, String(value)] as [string, string];
    });
}
