import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";
import type { Obligation } from "../../lib/types";
import { OperationsAlertsView } from "../OperationsAlerts";

const kinds = ["pending_batch", "analysis_running", "blocked_sell", "ledger_divergence", "frozen_quotes", "scan_degraded"];
const items = kinds.map((kind) => ({ kind, portfolio_id: "max", name: "MAX", headline: `${kind} headline`, age_s: 60 })) as unknown as Obligation[];

describe("OperationsAlertsView", () => {
  it("shows every obligation kind the Dock used to show", () => {
    const html = renderToStaticMarkup(<OperationsAlertsView items={items} lights={[]} pid={null} />);
    for (const kind of kinds) expect(html).toContain(`${kind} headline`);
  });
  it("links each to where it can be dealt with", () => {
    const html = renderToStaticMarkup(<OperationsAlertsView items={items.slice(0, 2)} lights={[]} pid={null} />);
    expect(html).toContain('href="#/review/max"');
    expect(html).toContain("observatory/max");
  });
  it("filters to the desk you came from", () => {
    const other = { ...items[2], portfolio_id: "max2", headline: "other desk" } as Obligation;
    const html = renderToStaticMarkup(<OperationsAlertsView items={[items[2], other]} lights={[]} pid="max" />);
    expect(html).toContain("blocked_sell headline");
    expect(html).not.toContain("other desk");
  });
  it("carries the status lights' detail", () => {
    const html = renderToStaticMarkup(<OperationsAlertsView items={[]} lights={[{ key: "scan", led: "warn", label: "SCAN 4✓ 1⚠", detail: ["Catalyst scored 35% of its usual board"] }]} pid={null} />);
    expect(html).toContain("Catalyst scored 35%");
  });
});
