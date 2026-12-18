import { describe, expect, it } from "vitest";
import type { DnaHistoryEntry } from "../../lib/types";
import { currentVersion, firstLine, historyDate, isCurrent, restoreDiff, sourceLabel } from "../dnaHistory";

const settings = {
  "universe.filters.min_market_cap_m": 50,
  "universe.filters.max_market_cap_m": 2000,
  max_positions: 12,
  max_position_pct: 15,
  default_stop_loss_pct: 8,
  enforce_max_positions: true,
  "constraint_enforcement.max_positions": "hard",
  "constraint_enforcement.max_position_pct": "hard",
};

function entry(over: Partial<DnaHistoryEntry> = {}): DnaHistoryEntry {
  return {
    version: 1,
    dna: "Buy small caps after an inflection.\nSell on a broken thesis.",
    dna_sha256: "x",
    settings,
    derivation: null,
    changed_at: "2026-11-01T09:00:00",
    source: "settings",
    chat_id: null,
    parent_id: null,
    rollback_changes: {},
    ...over,
  };
}

const config = {
  strategy_dna: "Buy small caps after an inflection.\nSell on a broken thesis.",
  universe: { filters: { min_market_cap_m: 50, max_market_cap_m: 2000 } },
  max_positions: 12,
  max_position_pct: 15,
  default_stop_loss_pct: 8,
  enforce_max_positions: true,
  constraint_enforcement: { max_positions: "hard", max_position_pct: "hard" },
};

describe("sourceLabel", () => {
  it("covers all six sources", () => {
    expect(sourceLabel(entry({ source: "settings" }))).toBe("Saved in Settings");
    expect(sourceLabel(entry({ source: "chat" }))).toBe("From a Talk First chat");
    expect(sourceLabel(entry({ source: "rollback" }))).toBe("Restored");
    expect(sourceLabel(entry({ source: "created" }))).toBe("Desk created");
    expect(sourceLabel(entry({ source: "forked", parent_id: "max" }))).toBe("Forked from max");
    expect(sourceLabel(entry({ source: "forked", parent_id: null }))).toBe("Forked from another desk");
    expect(sourceLabel(entry({ source: "baseline" }))).toBe("Before history began");
  });

  it("can title-case for Liquid Metal, leaving initials and desk ids alone", () => {
    expect(sourceLabel(entry({ source: "chat" }), { title: true })).toBe("From A Talk First Chat");
    expect(sourceLabel(entry({ source: "forked", parent_id: "max" }), { title: true })).toBe("Forked From max");
    expect(sourceLabel(entry({ source: "baseline" }), { title: true })).toBe("Before History Began");
  });
});

describe("isCurrent", () => {
  it("matches when the text and every setting match", () => {
    expect(isCurrent(entry(), config)).toBe(true);
  });
  it("ignores whitespace at the ends of the text, as the server's sha does", () => {
    expect(isCurrent(entry({ dna: `  ${config.strategy_dna}\n` }), config)).toBe(true);
  });
  it("does not match when the text differs", () => {
    expect(isCurrent(entry({ dna: "Something else" }), config)).toBe(false);
  });
  it("does not match when a setting differs", () => {
    expect(isCurrent(entry({ settings: { ...settings, max_positions: 10 } }), config)).toBe(false);
  });
  it("treats a missing config key as null", () => {
    const noCap = { ...config, universe: { filters: { min_market_cap_m: 50 } } };
    expect(isCurrent(entry({ settings: { ...settings, "universe.filters.max_market_cap_m": null } }), noCap)).toBe(true);
  });
  it("is false without a config", () => {
    expect(isCurrent(entry(), undefined)).toBe(false);
  });
});

describe("currentVersion", () => {
  it("is the newest matching entry", () => {
    const entries = [entry({ version: 3 }), entry({ version: 2, dna: "Other" }), entry({ version: 1 })];
    expect(currentVersion(entries, config)).toBe(3);
  });
  it("is null when nothing matches", () => {
    expect(currentVersion([entry({ dna: "Other" })], config)).toBeNull();
  });
});

describe("restoreDiff", () => {
  it("lists only the settings that change, with the Settings labels", () => {
    const old = entry({ settings: { ...settings, max_positions: 6, "universe.filters.max_market_cap_m": 300 } });
    // in the order Settings shows them
    expect(restoreDiff(old, config)).toEqual([
      { label: "Maximum positions", now: "12", restored: "6" },
      { label: "Maximum market cap ($M)", now: "2000", restored: "300" },
    ]);
  });
  it("is empty when only the text differs", () => {
    expect(restoreDiff(entry({ dna: "Other" }), config)).toEqual([]);
  });
  it("leaves out the enforcement switches that follow a number", () => {
    const old = entry({
      settings: { ...settings, max_positions: null, enforce_max_positions: false, "constraint_enforcement.max_positions": "disabled" },
    });
    expect(restoreDiff(old, config)).toEqual([{ label: "Maximum positions", now: "12", restored: "No limit" }]);
  });
  it("words an unset value and title-cases for Liquid Metal", () => {
    const old = entry({ settings: { ...settings, max_positions: null, "universe.filters.min_market_cap_m": null } });
    expect(restoreDiff(old, config, { title: true })).toEqual([
      { label: "Maximum Positions", now: "12", restored: "No Limit" },
      { label: "Minimum Market Cap ($M)", now: "50", restored: "Not Set" },
    ]);
    expect(restoreDiff(old, config)[1]).toEqual({ label: "Minimum market cap ($M)", now: "50", restored: "Not set" });
  });
});

describe("text helpers", () => {
  it("firstLine takes the first non-empty line and shortens a long one", () => {
    expect(firstLine("\n\nFirst line here.\nSecond")).toBe("First line here.");
    expect(firstLine("x".repeat(200), 20)).toBe(`${"x".repeat(19)}…`);
    expect(firstLine("   ")).toBe("No text");
  });
  it("historyDate shows a date and time, or says when it is unknown", () => {
    expect(historyDate("2026-11-01T09:05:00")).toBe("Nov 1, 2026, 9:05 AM");
    expect(historyDate(null)).toBe("Date not recorded");
    expect(historyDate(null, { title: true })).toBe("Date Not Recorded");
  });
});
