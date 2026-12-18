/** State and calls behind the Mandate section, shared by Classic and Liquid Metal:
 *  the document, the pass's live progress, the search box, the pass confirm and
 *  the one action in flight (with its failure in words). */
import { useState } from "react";
import {
  useMandate,
  useMandateActions,
  useMandatePass,
  type MandateAction,
} from "../../lib/hooks";
import type { CorePinResult, MandateDoc } from "../../lib/types";
import { pinnedStillCoreText, searchAnswer } from "./mandateModel";

export interface MandateController {
  doc: MandateDoc | undefined;
  loading: boolean;
  loadError: unknown;
  retry: () => void;
  query: string;
  setQuery: (q: string) => void;
  answer: string;
  confirming: boolean;
  ask: () => void;
  cancel: () => void;
  start: () => void;
  /** The pass button is off: a pass is running, or one is being started. */
  passBusy: boolean;
  act: (a: MandateAction) => void;
  /** The action in flight, as "kind:TICKER" ("pass" for the pass), else null. */
  busyKey: string | null;
  error: string | null;
  note: string | null;
  expanded: ReadonlySet<string>;
  expand: (list: string) => void;
}

export const actionKey = (a: MandateAction): string => ("ticker" in a ? `${a.kind}:${a.ticker}` : a.kind);

const message = (e: unknown) => (e instanceof Error ? e.message : String(e));

export function useMandateController(pid: string): MandateController {
  const mandate = useMandate(pid);
  const pass = useMandatePass(pid);
  const actions = useMandateActions(pid);
  const [query, setQuery] = useState("");
  const [confirming, setConfirming] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [note, setNote] = useState<string | null>(null);
  const [expanded, setExpanded] = useState<ReadonlySet<string>>(new Set());

  const doc = mandate.data ? { ...mandate.data, pass: pass.data ?? mandate.data.pass } : undefined;
  const act = (a: MandateAction) => {
    setError(null);
    setNote(null);
    actions.mutate(a, {
      onError: (e) => setError(message(e)),
      onSuccess: (result) => {
        if (a.kind === "unpin" && (result as CorePinResult).still_core_via_watchlist) {
          setNote(pinnedStillCoreText(a.ticker));
        }
      },
    });
  };
  return {
    doc,
    loading: mandate.isLoading,
    loadError: mandate.isError ? mandate.error : null,
    retry: () => void mandate.refetch(),
    query,
    setQuery,
    answer: doc ? searchAnswer(doc, query) : "",
    confirming,
    ask: () => setConfirming(true),
    cancel: () => setConfirming(false),
    start: () => {
      setConfirming(false);
      act({ kind: "pass" });
    },
    passBusy: doc?.pass.status === "running" || (actions.isPending && actions.variables?.kind === "pass"),
    act,
    busyKey: actions.isPending && actions.variables ? actionKey(actions.variables) : null,
    error,
    note,
    expanded,
    expand: (list) => setExpanded((prev) => new Set(prev).add(list)),
  };
}
