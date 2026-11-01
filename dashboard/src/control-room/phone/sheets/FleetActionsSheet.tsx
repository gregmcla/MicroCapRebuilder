/** Fleet ⋯ actions on the phone: the bulk runs (each opens its Prepare confirm
 *  in Manage), desk management, fleet Operations, Status and sound. */

import { useSyncExternalStore } from "react";
import { cycleSoundMode, getSoundMode, previewSoundMode, SOUND_MODE_DESCRIPTION, SOUND_MODE_LABEL, subscribeSoundMode } from "../../../lib/sounds";
import { useBulkOperations } from "../../fleet/management/useBulkOperations";
import type { BulkKind } from "../../fleet/management/state";
import { to } from "../../router";

function Action({ label, detail, onClick }: { label: string; detail: string; onClick: () => void }) {
  return (
    <button type="button" className="phone-act" onClick={onClick}>
      <b>{label}</b>
      <small>{detail}</small>
    </button>
  );
}

export default function FleetActionsSheet({ go, openStatus }: { go: (path: string) => void; openStatus: () => void }) {
  const bulk = useBulkOperations();
  const sound = useSyncExternalStore(subscribeSoundMode, getSoundMode, getSoundMode);
  const desks = bulk.portfolios.length;
  const run = (kind: BulkKind) => {
    bulk.request(kind);
    go(to.fleetManage);
  };
  return (
    <div className="phone-actions">
      <h3 className="phone-sheet-title">Fleet</h3>
      <Action label="Update all" detail={`Refresh prices for ${desks || "every"} desk${desks === 1 ? "" : "s"} in registry order. You confirm first.`} onClick={() => run("update")} />
      <Action label="Scan all" detail="Run discovery for each desk in turn. You confirm first." onClick={() => run("scan")} />
      <Action label="Analyze all" detail="Run each PM in turn. Proposals go to Trade Review." onClick={() => run("analyze")} />
      <div className="phone-gap" />
      <Action label="New portfolio" detail="Interview, then create a desk." onClick={() => go(to.fleetManage)} />
      <Action label="Registry" detail="Pause, resume or delete desks." onClick={() => go(to.fleetManage)} />
      <Action label="Fleet operations" detail="Everything the system did, newest first." onClick={() => go(to.operations())} />
      <Action label="Status" detail="Quotes, scans, portfolios and ledgers." onClick={openStatus} />
      <Action
        label={`Sound: ${SOUND_MODE_LABEL[sound]}`}
        detail={`${SOUND_MODE_DESCRIPTION[sound]} Tap to change.`}
        onClick={() => previewSoundMode(cycleSoundMode())}
      />
    </div>
  );
}
