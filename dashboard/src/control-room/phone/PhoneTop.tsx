/** Top of Home and each desk page on the phone: the MCR mark (home) and the
 *  market and status line, which opens Status. Scrolls with the page. */

import McrMark from "../chrome/McrMark";
import { useIntegrity } from "../chrome/useIntegrity";
import { useOverview } from "../lib/hooks";
import { to } from "../router";
import { useOpenPhoneSheet } from "./sheetContext";

const NOUN = { quotes: "Quotes", scan: "Scan", portfolios: "Portfolios", ledgers: "Ledgers" } as const;

export default function PhoneTop() {
  const open = useOpenPhoneSheet();
  const lights = useIntegrity();
  const { data: overview } = useOverview();
  const market = overview?.session_status === "regular_hours" ? "Market open" : "Market closed";
  const pending = lights.some((l) => l.pending);
  const problems = lights.filter((l) => l.led !== "ok" && !l.pending);
  return (
    <div className="phone-top">
      <a className="phone-home" href={to.fleet} aria-label="MCR home">
        <McrMark />
      </a>
      <button type="button" className="phone-status" onClick={() => open("status")}>
        <span>{market} ·</span>{" "}
        <em>{problems.length ? `${problems.map((l) => NOUN[l.key]).join(", ")} need${problems.length === 1 ? "s" : ""} a look` : pending ? "Reading the status" : "All systems normal"} ›</em>
      </button>
    </div>
  );
}
