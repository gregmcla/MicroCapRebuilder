import {
  useCallback,
  useMemo,
  useState,
  type ReactNode,
} from "react";
import { useQueryClient } from "@tanstack/react-query";
import { useAnalysisStore } from "../../../lib/store";
import type { AnalysisResult } from "../../../lib/types";
import { toast } from "../../../lib/toast";
import { crApi } from "../../lib/api";
import { usePortfolios } from "../../lib/hooks";
import {
  bulkCounts,
  bulkUpdateNote,
  createBulkJob,
  finishBulkJob,
  patchBulkResult,
  type BulkJobState,
  type BulkKind,
} from "./state";
import { BulkOperationsContext, type BulkOperationsValue } from "./bulk-context";

const sleep = (ms: number) => new Promise((resolve) => setTimeout(resolve, ms));

function errorMessage(error: unknown): string {
  return error instanceof Error ? error.message : "Unknown operation failure";
}

async function withTimeout<T>(promise: Promise<T>, ms: number): Promise<T> {
  return Promise.race([
    promise,
    new Promise<never>((_, reject) => {
      window.setTimeout(() => reject(new Error("Timed out waiting for the portfolio")), ms);
    }),
  ]);
}

export function BulkOperationsProvider({ children }: { children: ReactNode }) {
  const queryClient = useQueryClient();
  const portfolioQuery = usePortfolios();
  const portfolios = useMemo(
    () => (portfolioQuery.data?.portfolios ?? []).filter((portfolio) => portfolio.in_rotation),
    [portfolioQuery.data],
  );
  const setPortfolioAnalysis = useAnalysisStore((state) => state.setPortfolioAnalysis);
  const [job, setJob] = useState<BulkJobState | null>(null);
  const [confirmation, setConfirmation] = useState<BulkKind | null>(null);

  const updateResult = useCallback(
    (
      portfolioId: string,
      patch: Parameters<typeof patchBulkResult>[2],
      localJob: BulkJobState,
    ) => {
      const next = patchBulkResult(localJob, portfolioId, patch);
      setJob(next);
      return next;
    },
    [],
  );

  const invalidateFleet = useCallback(() => {
    void queryClient.invalidateQueries({ queryKey: ["cr", "overview"] });
    void queryClient.invalidateQueries({ queryKey: ["cr", "digest"] });
    void queryClient.invalidateQueries({ queryKey: ["cr", "status-vector"] });
    void queryClient.invalidateQueries({ queryKey: ["cr", "obligations"] });
  }, [queryClient]);

  const run = useCallback(
    async (kind: BulkKind) => {
      if (!portfolios.length || job?.status === "running") return;
      let localJob = createBulkJob(kind, portfolios);
      setJob(localJob);
      // Desks whose update left a holding without a new price, with the update's statement.
      const exceptions: string[] = [];

      for (const portfolio of portfolios) {
        localJob = updateResult(portfolio.id, { status: "running", detail: null, error: null }, localJob);
        try {
          if (kind === "update") {
            const updated = await withTimeout(crApi.updatePrices(portfolio.id), 30000);
            const note = updated.price_update?.message || "Prices and book snapshot updated";
            if (updated.price_update?.kept.length) exceptions.push(`${portfolio.name}: ${note}`);
            localJob = updateResult(
              portfolio.id,
              { status: "succeeded", detail: note, error: null },
              localJob,
            );
          } else if (kind === "scan") {
            await crApi.scan(portfolio.id);
            const deadline = Date.now() + 9 * 60 * 1000;
            let finalStatus = await crApi.scanStatus(portfolio.id);
            while (
              (finalStatus.status === "idle" || finalStatus.status === "running") &&
              Date.now() < deadline
            ) {
              await sleep(3000);
              finalStatus = await crApi.scanStatus(portfolio.id);
            }
            if (finalStatus.status !== "complete" || !finalStatus.result) {
              throw new Error(finalStatus.error || "Scan did not reach a complete state");
            }
            localJob = updateResult(
              portfolio.id,
              {
                status: "succeeded",
                detail: `${finalStatus.result.added} added · ${finalStatus.result.total_active} active`,
                error: null,
              },
              localJob,
            );
          } else {
            setPortfolioAnalysis(portfolio.id, "full", {
              status: "running",
              result: null,
              error: null,
            });
            const result = await crApi.analyze(portfolio.id, "full", true) as AnalysisResult;
            const proposed = result.summary?.total_proposed ?? result.approved?.length ?? 0;
            setPortfolioAnalysis(portfolio.id, "full", {
              status: "complete",
              result,
              error: null,
              analyzedAt: new Date().toLocaleTimeString(),
            });
            localJob = updateResult(
              portfolio.id,
              {
                status: "succeeded",
                detail: `${proposed} proposed · review remains in Decision Dock`,
                error: null,
              },
              localJob,
            );
          }
        } catch (error) {
          if (kind === "analyze") {
            setPortfolioAnalysis(portfolio.id, "full", {
              status: "error",
              result: null,
              error: errorMessage(error),
            });
          }
          localJob = updateResult(
            portfolio.id,
            { status: "failed", detail: null, error: errorMessage(error) },
            localJob,
          );
        }
        invalidateFleet();
      }

      localJob = finishBulkJob(localJob);
      setJob(localJob);
      invalidateFleet();
      if (kind === "update") {
        const note = bulkUpdateNote(localJob);
        if (exceptions.length) toast.warning("Update All Finished With Exceptions", exceptions.join(" "));
        else if (note) toast.info("Update All Finished", note);
      }
    },
    [invalidateFleet, job?.status, portfolios, setPortfolioAnalysis, updateResult],
  );

  const request = useCallback(
    (kind: BulkKind) => {
      if (job?.status === "running") return;
      setConfirmation(kind);
    },
    [job?.status],
  );

  const start = useCallback(
    (kind: BulkKind) => {
      if (job?.status === "running") return;
      setConfirmation(null);
      void run(kind);
    },
    [job?.status, run],
  );

  const confirm = useCallback(() => {
    if (!confirmation) return;
    const kind = confirmation;
    setConfirmation(null);
    void run(kind);
  }, [confirmation, run]);

  const value = useMemo<BulkOperationsValue>(
    () => ({
      job,
      confirmation,
      portfolios,
      request,
      start,
      cancelConfirmation: () => setConfirmation(null),
      confirm,
      clearCompleted: () => {
        if (job && bulkCounts(job).done === job.results.length && job.status === "complete") {
          setJob(null);
        }
      },
    }),
    [confirmation, confirm, job, portfolios, request, start],
  );

  return (
    <BulkOperationsContext.Provider value={value}>
      {children}
    </BulkOperationsContext.Provider>
  );
}
