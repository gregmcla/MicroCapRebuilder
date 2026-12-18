// Controls and Settings, one pop-up window with two tabs. Same actions and calls as Classic's Commands drawer.
import { play } from "../../../lib/sounds";
import { MODE_LABEL, usePortfolioCommandActions, watchAnalysis } from "../../commands/usePortfolioCommandActions";
import { to } from "../../router";
import { dateTime, titleWords } from "../sections/text";
import SettingsPane from "./SettingsPane";

const go = (hash: string) => {
  location.hash = hash;
};

function ControlsPane({ pid, name }: { pid: string; name: string }) {
  const a = usePortfolioCommandActions(pid, name);
  const scanBusy = a.scanning || a.scanMutation.isPending;
  const updateBusy = a.updateMutation.isPending;
  const failed = a.state.data?.price_failures?.length ?? 0;
  const stale = Object.keys(a.state.data?.stale_alerts ?? {}).length;
  const lastUpdate = a.updateMutation.data?.price_update;
  const scanError = a.scan.data?.status === "error" ? a.scan.data.error || a.scan.data.message || "The scan did not complete." : null;
  const when = a.scan.data?.finished_at || a.scan.data?.last_scanned;
  return (
    <>
      <section className="lm-group">
        <h3>Analyze</h3>
        <p className="lm-lead">Full evaluates the held book and new opportunities. Buys Only proposes buys with current cash. Sells Only evaluates held positions. Nothing trades until you approve it in Trade Review.</p>
        <div className="lm-acts">
          <button type="button" className="lm-btn pri" onClick={() => (a.analyzing ? watchAnalysis(pid) : a.launchAnalysis("full"))}>
            {a.analyzing ? "Watch" : "Full"}
          </button>
          <button type="button" className="lm-btn" disabled={a.analyzing} onClick={() => a.launchAnalysis("buys_only")}>Buys Only</button>
          <button type="button" className="lm-btn" disabled={a.analyzing} onClick={() => a.launchAnalysis("sells_only")}>Sells Only</button>
        </div>
        <div className="lm-ro"><span>Selected Slot</span><b>{MODE_LABEL[a.analysisMode]}</b></div>
        <div className="lm-ro"><span>Server Status</span><b>{titleWords(a.progress.data?.status ?? "idle")}</b></div>
      </section>
      <section className="lm-group">
        <h3>Update Prices</h3>
        <div className="lm-ro"><span>Current Freshness</span><b>{a.state.data?.timestamp ? dateTime(a.state.data.timestamp) : "Not Recorded"}</b></div>
        <div className="lm-ro"><span>Quote Exceptions</span><b className={failed + stale ? "amb" : undefined}>{failed + stale ? `${failed} Failed, ${stale} Stale` : "None"}</b></div>
        {lastUpdate?.kept.length ? (
          <p className="lm-warn"><b>Updated With Exceptions</b> {lastUpdate.message}</p>
        ) : lastUpdate?.message ? (
          <div className="lm-ro"><span>Last Update</span><b>{lastUpdate.message}</b></div>
        ) : null}
        <div className="lm-acts">
          <button
            type="button"
            className="lm-btn"
            disabled={updateBusy}
            onClick={() => {
              play("update");
              a.updateMutation.mutate();
            }}
          >
            {updateBusy ? "Updating…" : "Update Prices"}
          </button>
        </div>
      </section>
      <section className="lm-group">
        <h3>Scan</h3>
        <div className="lm-ro"><span>Last Completed</span><b>{when ? dateTime(when) : "Not Recorded"}</b></div>
        <div className="lm-ro"><span>Status</span><b className={scanError ? "amb" : undefined}>{titleWords(a.scan.data?.status ?? "unknown")}</b></div>
        {scanError ? <p className="lm-warn"><b>Last Scan Failed</b> {scanError}</p> : null}
        <div className="lm-acts">
          <button
            type="button"
            className="lm-btn"
            disabled={scanBusy}
            onClick={() => {
              play("scan");
              a.scanMutation.mutate();
            }}
          >
            {scanBusy ? "Scanning…" : "Scan"}
          </button>
        </div>
      </section>
      <section className="lm-group">
        <h3>Manual And Emergency</h3>
        <div className="lm-acts">
          <button type="button" className="lm-btn" onClick={() => go(to.manualTrade(pid, "buy"))}>Manual Trade</button>
          <button type="button" className="lm-btn" onClick={() => go(to.fleetManage)}>Lifecycle</button>
          <button type="button" className="lm-btn dq" onClick={() => go(to.emergency(pid))}>Close Every Position</button>
        </div>
      </section>
    </>
  );
}

export default function ControlsWindow({ pid, name, universe, tab, onClose }: { pid: string; name: string; universe?: string; tab: "commands" | "settings"; onClose(): void }) {
  return (
    <div className="lm-win" role="dialog" aria-label={`${name} controls and settings`}>
      <header>
        <div>
          <h2>{tab === "settings" ? "Settings" : "Controls"}</h2>
          <p className="lm-lead" style={{ margin: "2px 0 0" }}>{name}</p>
        </div>
        <button type="button" className="lm-btn sm" onClick={onClose}>Close</button>
      </header>
      <div className="psub">
        <div className="lm-seg">
          <button type="button" aria-current={tab === "commands"} onClick={() => go(to.commands(pid))}>Controls</button>
          <button type="button" aria-current={tab === "settings"} onClick={() => go(to.settings(pid))}>Settings</button>
        </div>
      </div>
      {tab === "settings" ? (
        <SettingsPane pid={pid} name={name} universe={universe} />
      ) : (
        <div className="pscroll">
          <ControlsPane pid={pid} name={name} />
        </div>
      )}
    </div>
  );
}
