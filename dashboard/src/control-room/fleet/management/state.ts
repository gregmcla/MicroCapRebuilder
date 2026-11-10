import type { PortfolioMeta } from "../../../lib/types";

export type BulkKind = "update" | "scan" | "analyze";
export type BulkPortfolioStatus = "queued" | "running" | "succeeded" | "failed";

export interface BulkPortfolioResult {
  id: string;
  name: string;
  status: BulkPortfolioStatus;
  detail: string | null;
  error: string | null;
}

export interface BulkJobState {
  id: string;
  kind: BulkKind;
  status: "running" | "complete";
  startedAt: string;
  finishedAt: string | null;
  currentId: string | null;
  results: BulkPortfolioResult[];
}

export function createBulkJob(
  kind: BulkKind,
  portfolios: PortfolioMeta[],
  startedAt = new Date().toISOString(),
): BulkJobState {
  return {
    id: `${kind}:${startedAt}`,
    kind,
    status: "running",
    startedAt,
    finishedAt: null,
    currentId: null,
    results: portfolios.map((portfolio) => ({
      id: portfolio.id,
      name: portfolio.name,
      status: "queued",
      detail: null,
      error: null,
    })),
  };
}

export function patchBulkResult(
  job: BulkJobState,
  portfolioId: string,
  patch: Partial<BulkPortfolioResult>,
): BulkJobState {
  return {
    ...job,
    currentId: patch.status === "running" ? portfolioId : job.currentId,
    results: job.results.map((result) =>
      result.id === portfolioId ? { ...result, ...patch } : result,
    ),
  };
}

export function finishBulkJob(
  job: BulkJobState,
  finishedAt = new Date().toISOString(),
): BulkJobState {
  return {
    ...job,
    status: "complete",
    currentId: null,
    finishedAt,
  };
}

export function bulkCounts(job: BulkJobState | null) {
  const results = job?.results ?? [];
  const succeeded = results.filter((result) => result.status === "succeeded").length;
  const failed = results.filter((result) => result.status === "failed").length;
  const done = succeeded + failed;
  return { done, succeeded, failed, total: results.length };
}

export function bulkLabel(kind: BulkKind): string {
  if (kind === "update") return "Update All";
  if (kind === "scan") return "Scan All";
  return "Analyze All";
}

/** What a finished Update All can say for the whole fleet in one line: the statement every
 *  desk's update made, when they all succeeded and agree. Otherwise null; the rows say it. */
export function bulkUpdateNote(job: BulkJobState | null): string | null {
  if (!job || job.kind !== "update" || job.status !== "complete" || !job.results.length) return null;
  const details = job.results.map((result) => (result.status === "succeeded" ? result.detail : null));
  const first = details[0];
  return first && details.every((detail) => detail === first) ? first : null;
}
