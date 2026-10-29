/** Update all, beside the main nav. It is Manage's own bulk "Update All":
 *  the same request() into the bulk-operations provider, and it opens fleet
 *  Manage so the same confirmation, progress and per-desk errors show there.
 *  No fetch of its own. Disabled while any bulk job runs. */
import { useCrRoute } from "../router";
import { useBulkOperations } from "../fleet/management/useBulkOperations";
import { requestUpdateAll, updateAllState } from "./updateAll";

export default function UpdateAllButton({ className }: { className: string }) {
  const [, go] = useCrRoute();
  const bulk = useBulkOperations();
  const state = updateAllState(bulk);

  return (
    <button
      type="button"
      className={`${className}${state.busy ? " busy" : ""}`}
      disabled={state.disabled}
      aria-busy={state.busy}
      title={state.title}
      onClick={() => requestUpdateAll(bulk.request, go)}
    >
      <svg viewBox="0 0 16 16" fill="none" stroke="currentColor" strokeWidth="1.6" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
        <path d="M13.2 6.4A5.4 5.4 0 0 0 3.3 5" />
        <path d="M2.8 9.6A5.4 5.4 0 0 0 12.7 11" />
        <path d="M13.4 2.6v3.8H9.6" />
        <path d="M2.6 13.4V9.6h3.8" />
      </svg>
      {state.label}
      {state.progress ? <span className="count">{state.progress}</span> : null}
    </button>
  );
}
