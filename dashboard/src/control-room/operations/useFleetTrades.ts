/** Every desk's ledger as Operations rows, for the Trades stream at fleet scope.
 *  The fleet record has no trade feed of its own; trades live in each desk's
 *  ledger. `loading` stays true until every desk has answered, so an empty
 *  Trades list is never shown while ledgers are still on their way. */
import { useMemo } from "react";
import { useQueries } from "@tanstack/react-query";
import { crApi } from "../lib/api";
import { transactionRows, type OperationsRow } from "./derive";

export function useFleetTradeRows(
  ids: readonly string[],
  enabled: boolean,
): { rows: OperationsRow[]; loading: boolean; failed: boolean; retry: () => void } {
  const results = useQueries({
    queries: ids.map((id) => ({
      queryKey: ["cr", "state", id],
      queryFn: () => crApi.state(id),
      refetchInterval: 30000,
      enabled,
    })),
  });
  const idKey = ids.join("|");
  const stamp = results.map((r) => r.dataUpdatedAt).join("|");
  const rows = useMemo(
    () => (enabled ? ids.flatMap((id, i) => transactionRows(results[i]?.data?.transactions ?? [], id)) : []),
    // eslint-disable-next-line react-hooks/exhaustive-deps -- results is a new array each render; the stamp tracks its data
    [enabled, idKey, stamp],
  );
  return {
    rows,
    loading: enabled && results.some((r) => r.isLoading),
    failed: enabled && results.some((r) => r.isError && !r.data),
    retry: () => results.forEach((r) => void r.refetch()),
  };
}
