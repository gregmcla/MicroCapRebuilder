// Settings that follow from a Strategy DNA edit (server: dna_change.py).
// A DNA is text the PM reads; discovery filters and limits are separate
// settings. When the DNA changes, the server proposes matching settings and
// the owner accepts or skips each one before the single validated save.

export interface DnaChange {
  path: string;
  label: string;
  before: unknown;
  after: number;
  why: string | null;
}

export interface DnaProposal {
  refined_dna: string | null;
  dna_sha256: string;
  changes: DnaChange[];
  derivation: { dna_sha256: string; values: Record<string, number> };
}

export interface AlignmentWarning {
  code: string;
  message: string;
  count?: number;
  of?: number;
  examples?: string[];
}

export interface DnaAlignment {
  derived: boolean;
  warnings: AlignmentWarning[];
  eligible_by_size: number | null;
}

/** Split a proposal into what will be saved and what the owner's own
 *  manual edit overrides. A manual edit to the same field always wins. */
export function proposalPlan(
  proposal: DnaProposal,
  accepted: ReadonlySet<string>,
  manualPaths: ReadonlySet<string>,
): { apply: DnaChange[]; overridden: DnaChange[] } {
  const apply: DnaChange[] = [];
  const overridden: DnaChange[] = [];
  for (const change of proposal.changes) {
    if (manualPaths.has(change.path)) overridden.push(change);
    else if (accepted.has(change.path)) apply.push(change);
  }
  return { apply, overridden };
}

/** The derivation stamp is saved only when the proposal was produced for the
 *  exact DNA being saved; a later DNA edit makes the proposal stale. */
export function derivationToSave(
  proposal: DnaProposal | null,
  proposalForDna: string | null,
  savingDna: string | undefined,
): DnaProposal["derivation"] | null {
  if (!proposal || proposalForDna == null || savingDna == null) return null;
  return proposalForDna.trim() === savingDna.trim() ? proposal.derivation : null;
}
