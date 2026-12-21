// The settings form, group by group. Shared by Classic and the new view so both edit the same fields.
import type { FieldDef } from "./settingsDraft";
import { RISK_CONTROL_FIELDS } from "./riskControls";

export interface GroupDef {
  id: string;
  label: string;
  detail: string;
  fields: FieldDef[];
}

// Settings that only act while Market Regime is on (scripts/market_regime.py
// regime_enabled gates them in risk_layer.py and ai_allocator.py).
const REGIME_ONLY = { path: "regime.enabled", note: "Only used when Market Regime is on" };

export const GROUPS: GroupDef[] = [
  {
    id: "mandate",
    label: "Mandate",
    detail: "The PM’s governing objective and investing posture.",
    fields: [
      {
        path: "strategy_dna",
        label: "Strategy DNA",
        detail: "Used by the PM on the next Analyze run.",
        kind: "textarea",
      },
      {
        path: "mandate_gate.mode",
        label: "Mandate gate",
        detail:
          "On: only companies judged inside this desk's DNA (in or borderline) can join the watchlist; your pins and overrides still apply. " +
          "Turning it on judges every scored company once (about $2 per 1,000) and lets each scan judge new names automatically, up to $5 a day. " +
          "Off: the watchlist is built by score alone.",
        kind: "switch",
        onValue: "enforce",
        writes: (after) => ({ "mandate_gate.mode": after ? "enforce" : "off" }),
      },
    ],
  },
  {
    id: "construction",
    label: "Portfolio construction",
    detail: "Target allocation and hard concentration controls.",
    fields: [
      {
        path: "risk_per_trade_pct",
        label: "Target allocation per trade (%)",
        detail: "Legacy key; this is a target allocation fraction, not loss at stop.",
        kind: "number",
        min: 0.1,
        max: 100,
        step: 0.1,
      },
      {
        path: "max_position_pct",
        label: "Maximum position (%)",
        detail: "Hard ceiling enforced by the canonical constraint policy.",
        kind: "number",
        min: 0.1,
        max: 100,
        step: 0.1,
      },
      {
        path: "max_invested_pct",
        label: "Maximum invested (%)",
        detail: "Portfolio-wide invested capital ceiling.",
        kind: "number",
        min: 0.1,
        max: 100,
        step: 0.1,
      },
      {
        path: "max_positions",
        label: "Maximum positions",
        detail: "Most names the desk may hold at once. Leave blank for no limit.",
        kind: "limit",
        min: 1,
        max: 998,
        step: 1,
        writes: (after) =>
          after == null
            ? { max_positions: null, enforce_max_positions: false, "constraint_enforcement.max_positions": "disabled" }
            : { max_positions: after, enforce_max_positions: true, "constraint_enforcement.max_positions": "hard" },
      },
      {
        path: "max_loss_at_stop_pct",
        label: "Maximum loss at stop (%)",
        detail: "Most any one position may lose, as a share of equity, if its stop fills.",
        kind: "number",
        min: 0.01,
        max: 100,
        step: 0.05,
        writes: (after) => ({ max_loss_at_stop_pct: after, max_loss_at_stop_source: "explicit" }),
      },
    ],
  },
  {
    id: "risk",
    label: "Risk",
    detail: "Default protection written onto new positions.",
    fields: [
      {
        path: "default_stop_loss_pct",
        label: "Default stop loss (%)",
        detail: "Manual Buy and PM allocation use this when no override is supplied.",
        kind: "number",
        min: 0.1,
        max: 100,
        step: 0.1,
      },
      {
        path: "default_take_profit_pct",
        label: "Default take profit (%)",
        detail: "Default target distance for newly opened positions.",
        kind: "number",
        min: 0.1,
        max: 1000,
        step: 0.1,
      },
      {
        path: "regime.enabled",
        label: "Market Regime",
        detail:
          "On: the PM sees the market regime, and a regime stop can tighten a position's stop. " +
          "Off: both are removed, so a position's stop comes from the PM's stop, the trailing stop or the volatility stop. " +
          "The label is still recorded on trades for comparison.",
        kind: "switch",
      },
      {
        path: "regime.pm_view",
        label: "Trend And Risk Weather",
        detail:
          "On: the PM is told the benchmark's trend (up or down) and its risk weather (calm, normal or stormy). " +
          "Off: the PM sees the older Bull, Sideways or Bear label instead.",
        kind: "switch",
        onlyWhenOn: REGIME_ONLY,
        offValue: "classic",
        writes: (after) => ({ "regime.pm_view": after ? "trend_weather" : "classic" }),
      },
      {
        path: "regime.stop_mode",
        label: "Flat Regime Stop",
        detail:
          "On: the regime stop stays the same distance below entry whatever the market does: the desk's Sideways " +
          "setting, which is 7% unless the desk has its own (MAX2 keeps 5%). Off: it moves with the label, " +
          "8% in a Bull market, 7% Sideways and 6% in a Bear market.",
        kind: "switch",
        onlyWhenOn: REGIME_ONLY,
        offValue: "by_label",
        writes: (after) => ({ "regime.stop_mode": after ? "flat" : "by_label" }),
      },
    ],
  },
  {
    id: "risk-controls",
    label: "Risk controls",
    detail: "Optional trading rules, each off by default. Off means the desk trades exactly as before.",
    fields: RISK_CONTROL_FIELDS,
  },
  {
    id: "model",
    label: "Model",
    detail: "The model that runs this desk’s Analyze.",
    // Filled in from the server's model list (modelField below).
    fields: [],
  },
  {
    id: "brief",
    label: "PM brief",
    detail: "What the PM is shown at each Analyze. These take effect at the next Analyze, with no rescan.",
    fields: [
      {
        path: "price_facts_prompt",
        label: "Price facts",
        detail:
          "On: every candidate and holding shows its 5, 20 and 60-day returns, its 14-day RSI and its " +
          "average daily range (ATR %), and the PM can cite them. Off: the PM sees price behaviour only as 0-100 scores.",
        kind: "switch",
        onValue: true,
      },
      {
        path: "candidate_tail_prompt",
        label: "More candidates",
        detail:
          "On: after the top 50 in full, the PM also sees the next names on the board (150 unless the desk " +
          "sets another number), one short line each, and may buy them. Off: the PM sees the top 50 only.",
        kind: "switch",
        onValue: true,
      },
      {
        path: "factor_efficacy_prompt",
        label: "Factor track record",
        detail:
          "On: the PM is shown which scoring factors (momentum, quality and the rest) have lately gone with better " +
          "returns than the S&P 500 and which have not, measured over the last 45 days and refreshed every night. " +
          "MAX never shows it. Off: the PM sees the scores only, not how well they have been working.",
        kind: "switch",
        onValue: true,
        onlyWhenOn: { path: "memory_enabled", note: "Only used when Memory is on" },
      },
    ],
  },
  {
    id: "memory",
    label: "Memory",
    detail: "What the PM remembers between runs.",
    fields: [
      {
        path: "memory_enabled",
        paths: ["memory_enabled", "journal_enabled"],
        label: "Memory",
        detail:
          "Off: Analyze reads no journal, lessons, past trades, rejections or performance notes, " +
          "and nothing new is written. Nothing is deleted; turning it back on restores them.",
        kind: "switch",
      },
    ],
  },
  {
    id: "discovery",
    label: "Discovery",
    detail:
      "The size, price and volume limits the scan enforces when it builds the candidate board. " +
      "Saving also updates the matching limits used when reading ETF holdings, so the two agree.",
    // Each field shows the value the scan reads (discovery.filters.*, see
    // StockDiscovery._passes_filters) and saves it there and to the same key
    // under universe.filters, which the ETF holdings source reads. The server
    // mirrors a universe.filters edit into discovery.filters, so both keys
    // always arrive equal.
    fields: [
      {
        path: "discovery.filters.min_market_cap_m",
        paths: ["discovery.filters.min_market_cap_m", "universe.filters.min_market_cap_m"],
        label: "Minimum market cap ($M)",
        detail: "The scan drops companies smaller than this. A name with no market cap on file is not dropped.",
        kind: "number",
        min: 0,
        step: 1,
      },
      {
        path: "discovery.filters.max_market_cap_m",
        paths: ["discovery.filters.max_market_cap_m", "universe.filters.max_market_cap_m"],
        label: "Maximum market cap ($M)",
        detail: "The scan drops companies larger than this. A name with no market cap on file is not dropped.",
        kind: "number",
        min: 0,
        step: 1,
      },
      {
        path: "discovery.filters.min_avg_volume",
        paths: ["discovery.filters.min_avg_volume", "universe.filters.min_avg_volume"],
        label: "Minimum average volume",
        detail:
          "Shares per day, averaged over 20 days. A name below it still passes if its last 5 days average at least twice this number, " +
          "unless the desk requires the average strictly.",
        kind: "number",
        min: 0,
        step: 1000,
      },
      {
        path: "discovery.filters.min_price",
        paths: ["discovery.filters.min_price", "universe.filters.min_price"],
        label: "Minimum price",
        detail: "The scan drops names priced below this. It must be above zero, because the scan reads zero as $5.",
        kind: "number",
        min: 0.01,
        step: 0.01,
      },
      {
        path: "discovery.filters.max_price",
        paths: ["discovery.filters.max_price", "universe.filters.max_price"],
        label: "Maximum price",
        detail: "The scan drops names priced above this.",
        kind: "number",
        min: 0,
        step: 0.01,
      },
    ],
  },
];
