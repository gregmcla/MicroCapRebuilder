/** Status on the phone: the same integrity lights as the desktop Status menu,
 *  as plain rows. Only problems take a warmer colour. */

import { useIntegrity } from "../../chrome/useIntegrity";
import { useOverview } from "../../lib/hooks";

const TITLE = { quotes: "Quotes", scan: "Scan", portfolios: "Portfolios", ledgers: "Ledgers" } as const;

export default function StatusSheet() {
  const lights = useIntegrity();
  const { data: overview } = useOverview();
  const open = overview?.session_status === "regular_hours";
  return (
    <div className="phone-actions">
      <h3 className="phone-sheet-title">Status</h3>
      <div className="phone-act static">
        <b>Market</b>
        <small>{open ? "Open." : overview?.execution_window?.message ?? "Closed."}</small>
      </div>
      {lights.map((light) => (
        <div key={light.key} className={`phone-act static${light.led === "ok" || light.pending ? "" : " warn"}`}>
          <b>{TITLE[light.key]}</b>
          {light.detail.map((line) => (
            <small key={line}>{line}</small>
          ))}
        </div>
      ))}
    </div>
  );
}
