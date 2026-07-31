import { useContext } from "react";
import { BulkOperationsContext, type BulkOperationsValue } from "./bulk-context";

export function useBulkOperations(): BulkOperationsValue {
  const value = useContext(BulkOperationsContext);
  if (!value) throw new Error("useBulkOperations must be used inside BulkOperationsProvider");
  return value;
}
