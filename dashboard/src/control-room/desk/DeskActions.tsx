/** Scan, Analyze and Update on the desk page, beside the Holdings heading.
 *  The same actions as the Commands drawer (usePortfolioCommandActions), so
 *  both behave alike: Analyze opens the live Analyze view, Scan and Update
 *  report through toasts. */

import { usePortfolioCommandActions, watchAnalysis } from "../commands/usePortfolioCommandActions";

export default function DeskActions({ pid, name }: { pid: string; name: string }) {
  const { analyzing, scanning, scanMutation, updateMutation, launchAnalysis } =
    usePortfolioCommandActions(pid, name);
  const scanBusy = scanning || scanMutation.isPending;
  const updateBusy = updateMutation.isPending;

  return (
    <div className="desk-actions" role="group" aria-label={`${name} actions`}>
      <button type="button" className="scan" disabled={scanBusy} onClick={() => scanMutation.mutate()}>
        {scanBusy ? "Scanning…" : "Scan"}
      </button>
      <button
        type="button"
        className="analyze"
        onClick={() => (analyzing ? watchAnalysis(pid) : launchAnalysis("full"))}
      >
        {analyzing ? "Watch" : "Analyze"}
      </button>
      <button type="button" className="update" disabled={updateBusy} onClick={() => updateMutation.mutate()}>
        {updateBusy ? "Updating…" : "Update"}
      </button>
    </div>
  );
}
