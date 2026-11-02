import { createContext } from "react";
import type { PortfolioMeta } from "../../../lib/types";
import type { BulkJobState, BulkKind } from "./state";

export interface BulkOperationsValue {
  job: BulkJobState | null;
  confirmation: BulkKind | null;
  portfolios: PortfolioMeta[];
  request: (kind: BulkKind) => void;
  /** Run a bulk job now, skipping the confirmation (the top bar's Update all). */
  start: (kind: BulkKind) => void;
  cancelConfirmation: () => void;
  confirm: () => void;
  clearCompleted: () => void;
}

export const BulkOperationsContext = createContext<BulkOperationsValue | null>(null);
