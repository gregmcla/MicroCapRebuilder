/** What the top bar's Update all shows and does. One click starts Manage's
 *  bulk "Update All" in the bulk-operations provider, with no confirmation;
 *  the button carries the progress and Manage keeps the per-desk results. */
import type { BulkOperationsValue } from "../fleet/management/bulk-context";
import { bulkCounts, bulkLabel } from "../fleet/management/state";

export function updateAllState({ job, portfolios }: Pick<BulkOperationsValue, "job" | "portfolios">) {
  const running = job?.status === "running";
  const updating = running && job.kind === "update";
  const counts = bulkCounts(job);
  return {
    busy: updating,
    disabled: running || !portfolios.length,
    label: updating ? "Updating" : "Update All",
    progress: updating ? `${counts.done}/${counts.total}` : null,
    title: updating
      ? `Updating every desk: ${counts.done}/${counts.total}`
      : running
        ? `Wait for ${bulkLabel(job.kind)} to finish`
        : !portfolios.length
          ? "No desks in rotation"
          : `Refresh prices and book snapshots for all ${portfolios.length} desks`,
  };
}

/** Start the update for every desk at once. */
export function startUpdateAll(start: BulkOperationsValue["start"]) {
  start("update");
}
