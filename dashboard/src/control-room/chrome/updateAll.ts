/** What the top bar's Update all shows and does. It is Manage's own bulk
 *  "Update All": request() into the bulk-operations provider, then fleet
 *  Manage, where the same confirmation, progress and per-desk errors show. */
import { to } from "../router";
import type { BulkOperationsValue } from "../fleet/management/bulk-context";
import { bulkCounts, bulkLabel } from "../fleet/management/state";

export function updateAllState({ job, portfolios }: Pick<BulkOperationsValue, "job" | "portfolios">) {
  const running = job?.status === "running";
  const updating = running && job.kind === "update";
  const counts = bulkCounts(job);
  return {
    busy: updating,
    disabled: running || !portfolios.length,
    label: updating ? "Updating" : "Update all",
    progress: updating ? `${counts.done}/${counts.total}` : null,
    title: updating
      ? `Updating every desk: ${counts.done}/${counts.total}`
      : running
        ? `Wait for ${bulkLabel(job.kind)} to finish`
        : !portfolios.length
          ? "No desks in rotation"
          : `Refresh prices and book snapshots for ${portfolios.length} desks. You confirm in Manage.`,
  };
}

/** Ask for the update (Manage shows the confirmation), then open Manage. */
export function requestUpdateAll(request: BulkOperationsValue["request"], go: (path: string) => void) {
  request("update");
  go(to.fleetManage);
}
