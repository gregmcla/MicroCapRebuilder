/** Static Phase 4 parity contract.
 *
 * This is deliberately data, not prose hidden in a plan: tests can fail when a
 * capability disappears, is duplicated, or loses its intended destination.
 */

export type CapabilityStatus = "live" | "shell" | "planned" | "excluded";
export type CapabilityArea =
  | "Fleet"
  | "Portfolio"
  | "Intelligence"
  | "Operations"
  | "Analyze"
  | "Trade Review"
  | "Management";

export const APPROVED_CAPABILITY_IDS = [
  "fleet-core",
  "fleet-briefing",
  "fleet-performance",
  "fleet-comparison",
  "fleet-movers",
  "fleet-exposure",
  "fleet-dna",
  "model-comparison",
  "since-yesterday",
  "bulk-update",
  "bulk-scan",
  "bulk-analyze",
  "portfolio-positions",
  "position-inspector",
  "company-info",
  "trade-review",
  "watchlist",
  "activity",
  "journal",
  "logs",
  "history",
  "manual-buy",
  "manual-sell",
  "portfolio-settings",
  "intel-performance",
  "intel-risk",
  "intel-factors",
  "intel-dna",
  "intel-lineage",
  "intel-trades",
  "intel-decisions",
  "ask-gscott",
  "update-prices",
  "scan",
  "analyze-full",
  "analyze-buys",
  "analyze-sells",
  "emergency-close",
  "portfolio-lifecycle",
] as const;

export type CapabilityId = (typeof APPROVED_CAPABILITY_IDS)[number];

export interface ControlRoomCapability {
  id: CapabilityId;
  label: string;
  area: CapabilityArea;
  destination: string | null;
  stage: string | null;
  status: CapabilityStatus;
  mutation: boolean;
}

export const CONTROL_ROOM_CAPABILITIES: ControlRoomCapability[] = [
  { id: "fleet-core", label: "Fleet instruments and Decision Dock", area: "Fleet", destination: "Fleet", stage: "Phase 3", status: "live", mutation: false },
  { id: "fleet-briefing", label: "Daily Digest / total-book briefing", area: "Fleet", destination: "Fleet → Briefing", stage: "4.2", status: "live", mutation: false },
  { id: "fleet-performance", label: "Cross-portfolio performance", area: "Fleet", destination: "Fleet → Briefing → Performance", stage: "4.2", status: "live", mutation: false },
  { id: "fleet-comparison", label: "Portfolio comparison and sorting", area: "Fleet", destination: "Fleet → Briefing", stage: "4.2", status: "live", mutation: false },
  { id: "fleet-movers", label: "Attention and top/bottom movers", area: "Fleet", destination: "Fleet → Briefing", stage: "4.2", status: "live", mutation: false },
  { id: "fleet-exposure", label: "Cross-portfolio exposure map", area: "Fleet", destination: "Fleet → Briefing → Exposure", stage: "4.2", status: "live", mutation: false },
  { id: "fleet-dna", label: "Cross-portfolio DNA cluster", area: "Fleet", destination: "Fleet → Briefing → Learning", stage: "4.2", status: "live", mutation: false },
  { id: "model-comparison", label: "Buy/sell model comparison", area: "Fleet", destination: "Fleet → Briefing → Learning", stage: "4.2", status: "live", mutation: false },
  { id: "since-yesterday", label: "Since-yesterday recap", area: "Fleet", destination: "Fleet → Briefing", stage: "4.2", status: "live", mutation: false },
  { id: "bulk-update", label: "Update All", area: "Management", destination: "Fleet → Portfolio Management", stage: "4.2", status: "live", mutation: true },
  { id: "bulk-scan", label: "Scan All", area: "Management", destination: "Fleet → Portfolio Management", stage: "4.2", status: "live", mutation: true },
  { id: "bulk-analyze", label: "Analyze All", area: "Management", destination: "Fleet → Portfolio Management", stage: "4.2", status: "live", mutation: true },
  { id: "portfolio-positions", label: "Portfolio positions", area: "Portfolio", destination: "Portfolio → Positions", stage: "Phase 3", status: "live", mutation: false },
  { id: "position-inspector", label: "Position Inspector", area: "Portfolio", destination: "Portfolio → Position Inspector", stage: "4.3", status: "live", mutation: false },
  { id: "company-info", label: "Company information", area: "Portfolio", destination: "Position Inspector → Company", stage: "4.3", status: "live", mutation: false },
  { id: "trade-review", label: "Proposal decisions and Execute", area: "Trade Review", destination: "Trade Review", stage: "Phase 3", status: "live", mutation: true },
  { id: "watchlist", label: "Watchlist and candidates", area: "Portfolio", destination: "Portfolio → Watchlist", stage: "4.4", status: "live", mutation: false },
  { id: "activity", label: "Transaction and system activity", area: "Operations", destination: "Operations Ledger", stage: "4.6", status: "live", mutation: false },
  { id: "journal", label: "PM Journal", area: "Portfolio", destination: "Portfolio → Journal", stage: "Phase 3", status: "live", mutation: false },
  { id: "logs", label: "Logs and system health", area: "Operations", destination: "Operations Ledger", stage: "4.6", status: "live", mutation: false },
  { id: "history", label: "Performance and trade history", area: "Portfolio", destination: "Portfolio → History", stage: "4.4", status: "live", mutation: false },
  { id: "manual-buy", label: "Manual Buy", area: "Portfolio", destination: "Portfolio → Manual Trade", stage: "4.7", status: "live", mutation: true },
  { id: "manual-sell", label: "Manual Sell", area: "Portfolio", destination: "Position Inspector → Actions", stage: "4.7", status: "live", mutation: true },
  { id: "portfolio-settings", label: "Portfolio Settings / Strategy DNA", area: "Management", destination: "Portfolio → Settings", stage: "4.7", status: "live", mutation: true },
  { id: "intel-performance", label: "Performance snapshot", area: "Intelligence", destination: "Intelligence → Snapshot", stage: "4.5", status: "live", mutation: false },
  { id: "intel-risk", label: "Risk snapshot", area: "Intelligence", destination: "Intelligence → Snapshot", stage: "4.5", status: "live", mutation: false },
  { id: "intel-factors", label: "Factor learning", area: "Intelligence", destination: "Intelligence → Learning", stage: "4.5", status: "live", mutation: false },
  { id: "intel-dna", label: "Strategy DNA", area: "Intelligence", destination: "Intelligence → Learning", stage: "4.5", status: "live", mutation: false },
  { id: "intel-lineage", label: "Ticker and strategy lineage", area: "Intelligence", destination: "Intelligence → Learning", stage: "4.5", status: "live", mutation: false },
  { id: "intel-trades", label: "Completed-trade record", area: "Intelligence", destination: "Intelligence → Record", stage: "4.5", status: "live", mutation: false },
  { id: "intel-decisions", label: "Decision-trace record", area: "Intelligence", destination: "Intelligence → Record", stage: "4.5", status: "live", mutation: false },
  { id: "ask-gscott", label: "Conversational audit surface", area: "Intelligence", destination: null, stage: null, status: "excluded", mutation: false },
  { id: "update-prices", label: "Update Prices", area: "Management", destination: "Portfolio → Commands", stage: "4.7", status: "live", mutation: true },
  { id: "scan", label: "Scan", area: "Management", destination: "Portfolio → Commands", stage: "4.7", status: "live", mutation: true },
  { id: "analyze-full", label: "Full Analyze", area: "Analyze", destination: "Analyze → Observatory", stage: "4.7", status: "live", mutation: true },
  { id: "analyze-buys", label: "Buys Only Analyze", area: "Analyze", destination: "Analyze mode selector", stage: "4.7", status: "live", mutation: true },
  { id: "analyze-sells", label: "Sells Only Analyze", area: "Analyze", destination: "Analyze mode selector", stage: "4.7", status: "live", mutation: true },
  { id: "emergency-close", label: "Emergency Close", area: "Management", destination: "Portfolio → Emergency Actions", stage: "4.7", status: "live", mutation: true },
  { id: "portfolio-lifecycle", label: "Portfolio create and lifecycle management", area: "Management", destination: "Fleet → Portfolio Management", stage: "4.8", status: "live", mutation: true },
];

/** Where each capability lands in the desktop structure. The acceptance list for it. */
export const CAPABILITY_HOME: Partial<Record<CapabilityId, "row" | "header" | "tab" | "side" | "page" | "strip">> = {
  "fleet-core": "page",
  "fleet-briefing": "page",
  "fleet-performance": "page",
  "fleet-comparison": "page",
  "fleet-movers": "page",
  "fleet-exposure": "page",
  "fleet-dna": "page",
  "model-comparison": "page",
  "since-yesterday": "page",
  "bulk-update": "row",
  "bulk-scan": "page",
  "bulk-analyze": "page",
  "portfolio-positions": "tab",
  "position-inspector": "side",
  "company-info": "side",
  "trade-review": "row",
  watchlist: "tab",
  activity: "page",
  journal: "tab",
  logs: "page",
  history: "tab",
  "manual-buy": "side",
  "manual-sell": "side",
  "portfolio-settings": "tab",
  "intel-performance": "tab",
  "intel-risk": "tab",
  "intel-factors": "tab",
  "intel-dna": "tab",
  "intel-lineage": "tab",
  "intel-trades": "tab",
  "intel-decisions": "tab",
  "update-prices": "header",
  scan: "header",
  "analyze-full": "header",
  "analyze-buys": "header",
  "analyze-sells": "header",
  "emergency-close": "tab",
  "portfolio-lifecycle": "page",
};

export function capabilityCounts(
  capabilities: readonly ControlRoomCapability[],
): Record<CapabilityStatus, number> {
  return capabilities.reduce<Record<CapabilityStatus, number>>(
    (counts, capability) => {
      counts[capability.status] += 1;
      return counts;
    },
    { live: 0, shell: 0, planned: 0, excluded: 0 },
  );
}
