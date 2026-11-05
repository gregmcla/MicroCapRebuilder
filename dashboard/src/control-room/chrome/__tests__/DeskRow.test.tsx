import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";
import type { PortfolioSummary } from "../../../lib/types";
import { DeskRowView } from "../DeskRow";

const desk = (id: string, name: string, status = "active") =>
  ({ id, name, status, equity: 1000, day_pnl: 10, session: { session_date: "2026-11-05", is_today: true, regular_pnl: 10, regular_pct: 1.25, extended_pnl: 0, extended_pct: 0, extended_kind: null } }) as unknown as PortfolioSummary;

const desks = [desk("max", "MAX"), desk("max2", "MAX2"), desk("old", "Old", "retired"), desk("rest", "Rest", "paused")];

const render = (over: Partial<Parameters<typeof DeskRowView>[0]> = {}) =>
  renderToStaticMarkup(
    <DeskRowView portfolios={desks} activeId="max" home={false} manage={false} operations={false} review={false} reviewHref="#/review" operationsHref="#/operations" openDecisions={0} beacon={null} {...over} />,
  );

describe("DeskRowView", () => {
  it("shows every desk in rotation, from the list rather than a remembered count", () => {
    const html = render();
    expect(html).toContain(">MAX<");
    expect(html).toContain(">MAX2<");
    expect(html).not.toContain(">Old<");
    expect(html).not.toContain(">Rest<");
  });

  it("marks the active desk and shows its Today", () => {
    const html = render();
    expect(html).toMatch(/class="deskb on"[^>]*aria-current="page"/);
    expect(html).toContain("+1.25%");
  });

  it("keeps Home, Trade Review with its count, Operations, Manage and the bulk beacon", () => {
    const html = render({ openDecisions: 2, beacon: { label: "Update · 1/5", href: "#/fleet/manage", running: true, failed: false } });
    expect(html).toContain(">Home<");
    expect(html).toContain("Trade Review");
    expect(html).toContain('aria-label="2 pending"');
    expect(html).toContain("Operations");
    expect(html).toContain("Manage");
    expect(html).toContain("Update · 1/5");
  });

  it("sends Operations to the desk you came from", () => {
    expect(render({ operationsHref: "#/operations/max" })).toContain('href="#/operations/max"');
  });
});
