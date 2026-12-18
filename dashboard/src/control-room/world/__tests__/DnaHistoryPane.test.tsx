import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";
import type { DnaHistoryEntry } from "../../lib/types";
import { DnaHistoryPaneView, type DnaHistoryPaneViewProps } from "../windows/DnaHistoryPane";

const settings = { max_positions: 12, max_position_pct: 15, default_stop_loss_pct: 8 };
const config = { strategy_dna: "Current text.", ...settings };

function entry(version: number, over: Partial<DnaHistoryEntry> = {}): DnaHistoryEntry {
  return {
    version,
    dna: `Old text ${version}.`,
    dna_sha256: "x",
    settings: { ...settings, max_positions: null },
    derivation: null,
    changed_at: "2026-11-01T09:00:00",
    source: "chat",
    chat_id: "c".repeat(32),
    parent_id: null,
    rollback_changes: {},
    ...over,
  };
}

function render(over: Partial<DnaHistoryPaneViewProps> = {}) {
  const noop = () => {};
  return renderToStaticMarkup(
    <DnaHistoryPaneView
      load={{ status: "ready", entries: [entry(2, { dna: "Current text.", settings, source: "rollback" }), entry(1)] }}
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

describe("DNA history in Liquid Metal Settings", () => {
  it("uses title case and marks the current version", () => {
    const html = render();
    expect(html).toContain("DNA History");
    expect(html).toContain(">Current<");
    expect(html).toContain("From A Talk First Chat");
    expect(html.split("Restore This Version").length - 1).toBe(1);
  });

  it("the confirm lists the settings and says it starts a rescan", () => {
    const html = render({ confirming: 1 });
    expect(html).toContain("Restore Version 1?");
    expect(html).toContain("Maximum Positions</b> 12 To No Limit");
    expect(html).toMatch(/rescan/);
  });

  it("empty history and a restore error read plainly", () => {
    expect(render({ load: { status: "ready", entries: [] } })).toContain("No versions yet.");
    expect(render({ confirming: 1, error: "invalid config update" })).toContain("The Server Rejected This Restore");
  });
});
