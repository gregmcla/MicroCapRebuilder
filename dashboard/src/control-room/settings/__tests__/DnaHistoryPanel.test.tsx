import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";
import type { DnaHistoryEntry } from "../../lib/types";
import { DnaHistoryView, type DnaHistoryViewProps } from "../DnaHistoryPanel";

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
const config = {
  strategy_dna: "Current text.",
  universe: { filters: { min_market_cap_m: 50, max_market_cap_m: 2000 } },
  max_positions: 12,
  max_position_pct: 15,
  default_stop_loss_pct: 8,
  enforce_max_positions: true,
  constraint_enforcement: { max_positions: "hard", max_position_pct: "hard" },
};

function entry(version: number, over: Partial<DnaHistoryEntry> = {}): DnaHistoryEntry {
  return {
    version,
    dna: `Old text ${version}.`,
    dna_sha256: "x",
    settings: { ...settings, max_positions: 6 },
    derivation: null,
    changed_at: "2026-11-01T09:00:00",
    source: "settings",
    chat_id: null,
    parent_id: null,
    rollback_changes: {},
    ...over,
  };
}
const current = entry(3, { dna: "Current text.", settings });
const older = entry(2);
const oldest = entry(1, { source: "baseline", changed_at: null });

function render(over: Partial<DnaHistoryViewProps> = {}) {
  const noop = () => {};
  return renderToStaticMarkup(
    <DnaHistoryView
      load={{ status: "ready", entries: [current, older, oldest] }}
      config={config}
      blocked={false}
      confirming={null}
      showAll={false}
      pending={false}
      error={null}
      outcome={null}
      onAsk={noop}
      onCancel={noop}
      onRestore={noop}
      onShowAll={noop}
      onRetry={noop}
      {...over}
    />,
  );
}

const count = (html: string, text: string) => html.split(text).length - 1;

describe("DNA history in Classic Settings", () => {
  it("marks the matching version Current and gives it no restore button", () => {
    const html = render();
    expect(html).toContain("DNA history");
    expect(count(html, ">Current<")).toBe(1);
    // two older versions, two restore buttons
    expect(count(html, "Restore this version")).toBe(2);
    const currentRow = html.slice(html.indexOf("Version 3"), html.indexOf("Version 2"));
    expect(currentRow).toContain("Current");
    expect(currentRow).not.toContain("Restore this version");
    expect(html).toContain("Before history began");
    expect(html).toContain("Date not recorded");
  });

  it("the restore confirm shows the full text and the settings, and says it starts a rescan", () => {
    const html = render({ confirming: 2 });
    expect(html).toContain("Restore version 2?");
    expect(html).toContain("Old text 2.");
    expect(html).toContain("The Strategy DNA goes back to this text:");
    expect(html).toContain("Maximum positions</b> 12 → 6");
    expect(html).toMatch(/rescan/);
    // the open version swaps its button for the confirm
    expect(count(html, "Restore this version")).toBe(1);
  });

  it("shows a restore error in words", () => {
    const html = render({ confirming: 2, error: "invalid config update: max_positions" });
    expect(html).toContain("The server rejected this restore");
    expect(html).toContain("invalid config update: max_positions");
  });

  it("says when there is no history yet", () => {
    const html = render({ load: { status: "ready", entries: [] } });
    expect(html).toContain("No versions yet.");
    expect(html).not.toContain("Restore this version");
  });

  it("a single entry that matches shows Current and nothing to restore", () => {
    const html = render({ load: { status: "ready", entries: [current] } });
    expect(count(html, ">Current<")).toBe(1);
    expect(html).not.toContain("Restore this version");
  });

  it("shows the latest five of many, with a way to see all", () => {
    const many = Array.from({ length: 8 }, (_, i) => entry(8 - i));
    const html = render({ load: { status: "ready", entries: many } });
    expect(count(html, "Restore this version")).toBe(5);
    expect(html).toContain("Show all 8 versions");
    expect(count(render({ load: { status: "ready", entries: many }, showAll: true }), "Restore this version")).toBe(8);
  });

  it("an older version identical to the current one is not offered for restore", () => {
    const html = render({ load: { status: "ready", entries: [current, older, entry(1, { dna: "Current text.", settings })] } });
    expect(html).toContain("Same as current");
    expect(count(html, "Restore this version")).toBe(1);
  });

  it("blocks restore while Settings has unsaved changes", () => {
    const html = render({ blocked: true });
    expect(html).toContain("Save or undo your unsaved changes before restoring a version.");
    expect(html).toMatch(/<button type="button" disabled="">Restore this version/);
  });

  it("reports a restore and a history error after it", () => {
    const html = render({ outcome: { version: 1, rescan: true, historyError: "OSError: disk full" } });
    expect(html).toContain("Restored version 1. The watchlist is rescanning in the background.");
    expect(html).toContain("this change was not added to the history: OSError: disk full");
  });

  it("loading and error states", () => {
    expect(render({ load: { status: "loading" } })).toContain("Loading DNA history…");
    const html = render({ load: { status: "error", message: "Not Found" } });
    expect(html).toContain("DNA history unavailable");
    expect(html).toContain("Not Found");
  });
});
