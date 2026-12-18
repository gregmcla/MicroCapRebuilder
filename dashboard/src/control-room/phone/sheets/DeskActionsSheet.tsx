/** A desk's ⋯ actions on the phone: every command from the desktop Commands
 *  drawer, through the same handlers. Emergency actions sits last, set apart. */

import { useState } from "react";
import { usePortfolioCommandActions } from "../../commands/usePortfolioCommandActions";
import { to, type AnalysisMode } from "../../router";

function Action({ label, detail, onClick, danger, disabled }: { label: string; detail: string; onClick: () => void; danger?: boolean; disabled?: boolean }) {
  return (
    <button type="button" className={`phone-act${danger ? " danger" : ""}`} onClick={onClick} disabled={disabled}>
      <b>{label}</b>
      <small>{detail}</small>
    </button>
  );
}

const MODES: { mode: AnalysisMode; label: string; detail: string }[] = [
  { mode: "full", label: "Full analysis", detail: "Buys and sells." },
  { mode: "buys_only", label: "Buys only", detail: "Look for new positions." },
  { mode: "sells_only", label: "Sells only", detail: "Review current holdings for exits." },
];

export default function DeskActionsSheet({ pid, name, go }: { pid: string; name: string; go: (path: string) => void }) {
  const actions = usePortfolioCommandActions(pid, name);
  const [analyze, setAnalyze] = useState(false);

  if (analyze) {
    return (
      <div className="phone-actions">
        <div className="phone-sheet-head">
          <h3 className="phone-sheet-title">Analyze {name}</h3>
          <button type="button" className="phone-textbtn" onClick={() => setAnalyze(false)}>Back</button>
        </div>
        <p className="phone-sheet-note">Opens Analyze and runs the PM live. Proposals go to Trade Review; nothing trades.</p>
        {MODES.map((m) => (
          <Action key={m.mode} label={m.label} detail={m.detail} onClick={() => actions.launchAnalysis(m.mode)} disabled={actions.analyzing} />
        ))}
      </div>
    );
  }

  return (
    <div className="phone-actions">
      <h3 className="phone-sheet-title">{name}</h3>
      <Action
        label={actions.analyzing ? "Watch" : "Analyze…"}
        detail={actions.analyzing ? "Analyze is running now. Open the live run." : "The PM reviews the book. Proposals arrive in Trade Review, and nothing trades."}
        onClick={() => (actions.analyzing ? go(to.observatory(pid, "running")) : setAnalyze(true))}
      />
      <Action
        label={actions.updateMutation.isPending ? "Updating prices…" : "Update prices"}
        detail="Fetch quotes and save a checked book snapshot."
        onClick={() => actions.updateMutation.mutate()}
        disabled={actions.updateMutation.isPending}
      />
      <Action
        label={actions.scanning || actions.scanMutation.isPending ? "Scan (running)" : "Scan"}
        detail="Rebuild the watchlist from the universe."
        onClick={() => actions.scanMutation.mutate()}
        disabled={actions.scanning || actions.scanMutation.isPending}
      />
      <Action label="Manual buy" detail="Your own trade, with a fresh quote and review." onClick={() => go(to.manualTrade(pid, "buy"))} />
      <Action label="Manual sell" detail="Sell all or part of a holding yourself." onClick={() => go(to.manualTrade(pid, "sell"))} />
      <Action label="Settings" detail="Name, universe, limits, stops and targets." onClick={() => go(to.settings(pid))} />
      <div className="phone-gap" />
      <Action label="Emergency actions…" detail="Halt the desk or close positions. Each one asks you to confirm." onClick={() => go(to.emergency(pid))} danger />
    </div>
  );
}
