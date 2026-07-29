/** TanStack Query hooks for system logs and Claude narrative. */

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { api } from "../lib/api";
import type { SystemLogsResponse, NarrativeResponse, OperatorHealthResponse } from "../lib/types";

export function useSystemLogs() {
  return useQuery<SystemLogsResponse>({
    queryKey: ["system-logs"],
    queryFn: () => api.getSystemLogs(),
    refetchInterval: 60_000,
    staleTime: 30_000,
  });
}

export function useOperatorHealth() {
  return useQuery<OperatorHealthResponse>({
    queryKey: ["operator-health"],
    queryFn: () => api.getOperatorHealth(),
    refetchInterval: 30_000,
    staleTime: 15_000,
  });
}

export function useSystemNarrative(logDate?: string) {
  return useQuery<NarrativeResponse>({
    queryKey: ["system-narrative", logDate],
    queryFn: () => api.generateNarrative(logDate),
    staleTime: 10 * 60 * 1000,  // 10 min — matches server cache
    retry: false,               // don't retry Claude failures
    enabled: false,             // never auto-fetch — Claude call only fires from the Generate/Regenerate button
  });
}

export function useRegenerateNarrative(logDate?: string) {
  const queryClient = useQueryClient();
  // useMutation gives callers isPending for the Regenerate button spinner.
  // Calls with regenerate=true so the server bypasses its 10-min cache,
  // then writes the result directly into the query cache.
  return useMutation({
    mutationFn: () => api.generateNarrative(logDate, true),
    onSuccess: (result) => {
      queryClient.setQueryData(["system-narrative", logDate], result);
    },
  });
}
