/** Update all, beside the main nav: one click runs Manage's bulk "Update
 *  All" for every desk, with no confirmation, and shows its progress here.
 *  No fetch of its own. Disabled while any bulk job runs. */
import { useBulkOperations } from "../fleet/management/useBulkOperations";
import { startUpdateAll, updateAllState } from "./updateAll";

export default function UpdateAllButton({ className }: { className: string }) {
  const bulk = useBulkOperations();
  const state = updateAllState(bulk);

  return (
    <button
      type="button"
      className={`${className}${state.busy ? " busy" : ""}`}
      disabled={state.disabled}
      aria-busy={state.busy}
      title={state.title}
      onClick={() => startUpdateAll(bulk.start)}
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
