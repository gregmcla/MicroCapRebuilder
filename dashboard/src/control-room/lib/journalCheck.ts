/** What, if anything, was actually checked against the ledger for a journal entry.
 *
 *  The backend (scripts/portfolio_journal.commit_journal) records `journal_contract`
 *  >= 2, a `trace_id` and an `outcome` on an entry only when it was committed after
 *  the cycle's executions were matched to the transactions the execute path wrote.
 *  Older entries and factory notes carry none of these, so they get no statement.
 *  Only the execution record is checked; the PM's prose is not. */
export function ledgerCheckStatement(version: Record<string, unknown> | null | undefined): string | null {
  if (!version) return null;
  const contract = version.journal_contract;
  const trace = version.trace_id;
  const outcome = version.outcome;
  if (typeof contract !== "number" || contract < 2) return null;
  if (typeof trace !== "string" || !trace.trim()) return null;
  if (typeof outcome !== "string" || !outcome.trim()) return null;
  return "Execution record matched to ledger transactions";
}
