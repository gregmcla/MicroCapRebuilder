import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it, vi } from "vitest";
import type { Obligation } from "../../lib/types";
import { parseHash, to } from "../../router";
import { BulkOperationsContext, type BulkOperationsValue } from "../../fleet/management/bulk-context";
import { barModel } from "../barModel";
import DeskActionsSheet from "../sheets/DeskActionsSheet";
import FleetActionsSheet from "../sheets/FleetActionsSheet";
import NavigatorSheet from "../sheets/NavigatorSheet";

const names: Record<string, string> = { max: "MAX", max2: "MAX2", stranger: "Stranger" };
const nameOf = (id: string) => names[id];
const pending = (pid: string, total: number): Obligation =>
  ({ kind: "pending_batch", portfolio_id: pid, name: names[pid], batch: { mode: "full", trace_id: null, buys: total, sells: 0, total } }) as unknown as Obligation;

describe("barModel", () => {
  it("names Fleet with no section", () => {
    expect(barModel(parseHash(to.fleet), nameOf, [])).toMatchObject({ place: "Fleet", section: null, actions: "fleet", hidden: false, pending: null });
  });
  it("names the desk and its section", () => {
    expect(barModel(parseHash(to.journal("max")), nameOf, [])).toMatchObject({ place: "MAX", section: "Journal", actions: "desk" });
    expect(barModel(parseHash(to.watchlist("max2")), nameOf, [])).toMatchObject({ place: "MAX2", section: "Watchlist" });
    expect(barModel(parseHash(to.operations("max")), nameOf, [])).toMatchObject({ place: "MAX", section: "Operations", actions: "desk" });
    expect(barModel(parseHash(to.operations()), nameOf, [])).toMatchObject({ place: "Fleet", section: "Operations", actions: "fleet" });
  });
  it("names the desk's workspace for a Talk First link, which a phone shows as the desk", () => {
    const desk = barModel(parseHash(to.desk("max")), nameOf, []);
    expect(barModel(parseHash(to.talk("max")), nameOf, [])).toMatchObject({ place: "MAX", section: desk.section, hidden: false });
  });
  it("steps aside for Settings and Manual trade, which keep their own review bar", () => {
    expect(barModel(parseHash(to.settings("max")), nameOf, []).hidden).toBe(true);
    expect(barModel(parseHash(to.manualTrade("max", "buy")), nameOf, []).hidden).toBe(true);
  });
  it("counts proposals across the whole fleet and points at the first desk that has them", () => {
    const model = barModel(parseHash(to.desk("stranger")), nameOf, [pending("max2", 3), pending("max", 7)]);
    expect(model.pending).toEqual({ total: 10, firstPid: "max2" });
  });
});

describe("action and navigator sheets", () => {
  const withQuery = (node: React.ReactNode) =>
    renderToStaticMarkup(<QueryClientProvider client={new QueryClient()}>{node}</QueryClientProvider>);

  it("desk actions list every command, with Emergency actions last", () => {
    const html = withQuery(<DeskActionsSheet pid="max" name="MAX" go={vi.fn()} />);
    const order = ["Analyze", "Update prices", "Scan", "Manual buy", "Manual sell", "Settings", "Emergency actions"].map((label) => html.indexOf(label));
    expect(order.every((i) => i >= 0)).toBe(true);
    expect([...order].sort((a, b) => a - b)).toEqual(order);
  });

  it("fleet actions list the bulk runs, management, Status and sound", () => {
    const bulk = { job: null, confirmation: null, portfolios: [], request: vi.fn(), start: vi.fn(), cancelConfirmation: vi.fn(), confirm: vi.fn(), clearCompleted: vi.fn() } as unknown as BulkOperationsValue;
    const html = withQuery(
      <BulkOperationsContext.Provider value={bulk}>
        <FleetActionsSheet go={vi.fn()} openStatus={vi.fn()} />
      </BulkOperationsContext.Provider>,
    );
    for (const label of ["Update all", "Scan all", "Analyze all", "New portfolio", "Registry", "Fleet operations", "Status", "Sound"]) {
      expect(html).toContain(label);
    }
  });

  it("the navigator lists Fleet, every desk, then the open desk's sections", () => {
    const html = renderToStaticMarkup(
      <NavigatorSheet
        route={parseHash(to.desk("max"))}
        desks={[
          { id: "max", name: "MAX", equity: 5690441, total_return_pct: 13.81 },
          { id: "max2", name: "MAX2", equity: 5573834, total_return_pct: 11.48 },
        ]}
        go={vi.fn()}
      />,
    );
    for (const label of ["Fleet", "MAX2", "In MAX", "Positions", "Journal", "Watchlist", "History", "Intelligence", "Operations", "Settings"]) {
      expect(html).toContain(label);
    }
  });
});
