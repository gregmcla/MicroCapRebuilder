import type { FieldDef } from "./settingsDraft";

// Review phase 6: opt-in trading switches, each off by default. With a switch
// off the desk trades exactly as before. The server validates every save.
export const RISK_CONTROL_FIELDS: FieldDef[] = [
  {
    path: "constraint_enforcement.sector_limit_pct",
    label: "Sector limit",
    detail:
      "On: a buy is cut back or refused if it would put more than the sector limit below into one sector. " +
      "Nothing already held is sold to meet it. A stock whose sector is unknown is not counted and not blocked.",
    kind: "switch",
    onValue: "hard",
    writes: (after) => ({ "constraint_enforcement.sector_limit_pct": after ? "hard" : "disabled" }),
  },
  {
    path: "enhanced_trading.layer3.sector_limit_pct",
    label: "Sector limit (%)",
    detail: "Most of equity one sector may hold. Used only while the sector limit is on.",
    kind: "number",
    min: 1,
    max: 100,
    step: 1,
  },
  {
    path: "constraint_enforcement.top3_limit_pct",
    label: "Top-3 limit",
    detail:
      "On: a buy is cut back or refused if the three largest positions together would exceed the top-3 limit below. " +
      "Nothing already held is sold to meet it.",
    kind: "switch",
    onValue: "hard",
    writes: (after) => ({ "constraint_enforcement.top3_limit_pct": after ? "hard" : "disabled" }),
  },
  {
    path: "enhanced_trading.layer3.top3_limit_pct",
    label: "Top-3 limit (%)",
    detail: "Most of equity the three largest positions may hold together. Used only while the top-3 limit is on.",
    kind: "number",
    min: 1,
    max: 100,
    step: 1,
  },
  {
    path: "execution.protective_sells_on_crash_days",
    label: "Stop sales on crash days",
    detail:
      "On: a stop sale is not thrown out as bad data when the stock has fallen more than 30% (even below half its last close), " +
      "as long as Yahoo and Public.com show the same price. Without a second price (outside market hours) the sale waits " +
      "for a retry instead of being dropped. Buys keep the bad-data check.",
    kind: "switch",
    onValue: true,
    writes: (after) => ({ "execution.protective_sells_on_crash_days": after === true }),
  },
  {
    path: "execution.protective_sells_skip_drift_guard",
    label: "Stop sales past the 2% price check",
    detail:
      "On: a stop sale whose price moved more than 2% after Analyze still goes through at the new price, as long as " +
      "that price is still at or below the stop. Buys, and sales that bounced back above the stop, are still dropped.",
    kind: "switch",
    onValue: true,
    writes: (after) => ({ "execution.protective_sells_skip_drift_guard": after === true }),
  },
];
