import { describe, expect, it } from "vitest";
import type { PortfolioMeta } from "../../../../lib/types";
import {
  bulkCounts,
  createBulkJob,
  finishBulkJob,
  patchBulkResult,
} from "../state";

const portfolios = [
  { id: "a", name: "Alpha" },
  { id: "b", name: "Beta" },
] as PortfolioMeta[];

describe("bulk operation accounting", () => {
  it("keeps registry order and initializes every portfolio exactly once", () => {
    const job = createBulkJob("scan", portfolios, "2026-07-30T12:00:00Z");
    expect(job.results.map((result) => result.id)).toEqual(["a", "b"]);
    expect(job.results.every((result) => result.status === "queued")).toBe(true);
  });

  it("preserves successful results when another portfolio fails", () => {
    let job = createBulkJob("update", portfolios, "2026-07-30T12:00:00Z");
    job = patchBulkResult(job, "a", { status: "succeeded", detail: "Book updated" });
    job = patchBulkResult(job, "b", { status: "failed", error: "timeout" });
    job = finishBulkJob(job, "2026-07-30T12:01:00Z");
    expect(bulkCounts(job)).toEqual({ done: 2, succeeded: 1, failed: 1, total: 2 });
    expect(job.results[0]).toMatchObject({ status: "succeeded", detail: "Book updated" });
    expect(job.results[1]).toMatchObject({ status: "failed", error: "timeout" });
  });
});
