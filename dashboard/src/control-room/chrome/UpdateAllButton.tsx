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
      {state.label}
    </button>
  );
}
