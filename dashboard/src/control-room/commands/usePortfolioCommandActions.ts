/** Desk commands shared by the desktop Commands drawer and the phone action
 *  sheet: one Update prices, Scan and Analyze path, so both surfaces behave
 *  identically. */

import { useState } from "react";
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { toast } from "../../lib/toast";
import {
  useAnalyzeProgress,
  useDeskState,
  useScanStatus,
  useStatusVector,
} from "../lib/hooks";
import { crApi } from "../lib/api";
import { to, type AnalysisMode } from "../router";
import { play } from "../../lib/sounds";

export const MODE_LABEL: Record<AnalysisMode, string> = {
  full: "Full",
  buys_only: "Buys Only",
  sells_only: "Sells Only",
};

/** Jump to a desk's live Analyze run (the same destination as Home's Watch). */
export function watchAnalysis(pid: string) {
  window.location.hash = to.observatory(pid, "running").slice(1);
}

async function refreshPortfolioQueries(
  queryClient: ReturnType<typeof useQueryClient>,
  pid: string,
) {
  await Promise.all([
    queryClient.invalidateQueries({ queryKey: ["cr", "state", pid] }),
    queryClient.invalidateQueries({ queryKey: ["cr", "overview"] }),
    queryClient.invalidateQueries({ queryKey: ["cr", "status-vector"] }),
    queryClient.invalidateQueries({ queryKey: ["cr", "obligations"] }),
    queryClient.invalidateQueries({ queryKey: ["cr", "risk", pid] }),
    queryClient.invalidateQueries({ queryKey: ["cr", "warnings", pid] }),
    queryClient.invalidateQueries({ queryKey: ["cr", "operations"] }),
  ]);
}

export function usePortfolioCommandActions(pid: string, portfolioName: string) {
  const queryClient = useQueryClient();
  const state = useDeskState(pid);
  const scan = useScanStatus(pid);
  const vector = useStatusVector();
  const [analysisMode, setAnalysisMode] = useState<AnalysisMode>("full");
  const progress = useAnalyzeProgress(pid, true, analysisMode);
  const [modeMenuOpen, setModeMenuOpen] = useState(false);

  const deskStatus = vector.data?.desks.find((desk) => desk.portfolio_id === pid);
  const analyzing = deskStatus?.analyzing || progress.data?.status === "running";
  const scanning = scan.data?.status === "running";

  const updateMutation = useMutation({
    mutationFn: () => crApi.updatePrices(pid),
    onSuccess: async (result) => {
      await refreshPortfolioQueries(queryClient, pid);
      const note = result.price_update?.message;
      if (result.price_failures?.length) {
        toast.warning(
          "Prices Updated With Exceptions",
          note || `No New Price For ${result.price_failures.join(", ")}.`,
        );
      } else {
        toast.success("Prices Updated", note || `${portfolioName} now reflects the latest fetched book.`);
      }
    },
  });

  const scanMutation = useMutation({
    mutationFn: () => crApi.scan(pid),
    onSuccess: async () => {
      await Promise.all([
        queryClient.invalidateQueries({ queryKey: ["cr", "scan-status", pid] }),
        queryClient.invalidateQueries({ queryKey: ["cr", "watchlist", pid] }),
        queryClient.invalidateQueries({ queryKey: ["cr", "fleet-health"] }),
      ]);
      toast.info("Scan started", `${portfolioName} is rebuilding its candidate board.`);
    },
  });

  const launchAnalysis = (mode: AnalysisMode) => {
    if (analyzing) return;
    play("analyzeIgnition");
    setAnalysisMode(mode);
    setModeMenuOpen(false);
    const launchMs = Date.now();
    const analysisRequest = crApi.analyze(pid, mode, true);
    window.location.hash = to.observatory(pid, "launching", mode, launchMs).slice(1);
    void analysisRequest
      .then(async () => {
        await Promise.all([
          queryClient.invalidateQueries({ queryKey: ["cr", "pending", pid, mode] }),
          queryClient.invalidateQueries({ queryKey: ["cr", "analyze-progress", pid, mode] }),
          queryClient.invalidateQueries({ queryKey: ["cr", "status-vector"] }),
          queryClient.invalidateQueries({ queryKey: ["cr", "obligations"] }),
        ]);
      })
      .catch((error) => {
        play("analyzeError");
        toast.error(
          `${MODE_LABEL[mode]} Analyze failed`,
          error instanceof Error ? error.message : String(error),
        );
        window.location.hash = to.commands(pid).slice(1);
      });
  };

  return {
    state,
    scan,
    analysisMode,
    progress,
    modeMenuOpen,
    setModeMenuOpen,
    analyzing,
    scanning,
    updateMutation,
    scanMutation,
    launchAnalysis,
  };
}
