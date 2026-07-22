/** TanStack Query hook for portfolio state with 30s polling. */

import { useEffect } from "react";
import { useQuery } from "@tanstack/react-query";
import { api } from "../lib/api";
import { usePortfolioStore, useFreshnessStore } from "../lib/store";
import type { PortfolioState } from "../lib/types";

export function usePortfolioState() {
  const portfolioId = usePortfolioStore((s) => s.activePortfolioId);
  const setTimestamp = useFreshnessStore((s) => s.setTimestamp);

  const query = useQuery<PortfolioState>({
    queryKey: ["portfolioState", portfolioId],
    queryFn: () => api.getState(portfolioId),
    refetchInterval: 30_000,
    enabled: portfolioId !== "overview" && portfolioId !== "logs",
  });

  // Drive the freshness indicator from the server's own `timestamp` field
  // (set when the backend built this state — i.e. the last successful
  // fetch/poll), not a client-side clock. Runs on every successful fetch —
  // the initial load, the 30s poll, and any query-invalidation refetch
  // (e.g. after the manual UPDATE button) — and is keyed per-portfolio so
  // switching desks shows that desk's own data age.
  useEffect(() => {
    if (query.data?.timestamp) {
      setTimestamp(portfolioId, query.data.timestamp);
    }
  }, [portfolioId, query.data?.timestamp, setTimestamp]);

  return query;
}

export function usePortfolioRefresh() {
  const portfolioId = usePortfolioStore((s) => s.activePortfolioId);

  return useQuery<PortfolioState>({
    queryKey: ["portfolioState", portfolioId],
    queryFn: () => api.refreshState(portfolioId),
    enabled: false, // only runs when manually triggered
  });
}
