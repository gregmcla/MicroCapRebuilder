import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";
import type { PortfolioState, PortfolioSummary, SessionFigures } from "../../../lib/types";
import { parseHash, to } from "../../router";
import { DeskActionsView, DeskHeaderView } from "../DeskHeader";
import { deskTabOf } from "../deskTabs";

const figures: SessionFigures = { session_date: "2026-11-05", is_today: true, regular_pnl: 27071, regular_pct: 0.48, extended_pnl: 22989, extended_pct: 0.41, extended_kind: "after_hours" };
const summary = { id: "max", name: "MAX", equity: 5642241, cash: 149310, all_time_pnl: 642241, total_return_pct: 12.84, session: figures } as unknown as PortfolioSummary;
const state = { cash: 149310, total_equity: 5642241, positions: [{ market_value: 100, unrealized_pnl: 10 }], config: { strategy_dna: "Be bold." }, pm_model: "claude-sonnet-5-5", starting_capital: 5000000, snapshots: [], session: figures } as unknown as PortfolioState;

describe("DeskHeaderView", () => {
  const html = renderToStaticMarkup(<DeskHeaderView summary={summary} state={state} />);
  it("shows All-Time, Open P&L, Today and After Hours", () => {
    for (const label of ["All-Time", "Open P&amp;L", "Today", "After Hours"]) expect(html).toContain(label);
  });
  it("shows the value, cash, model and Portfolio DNA", () => {
    expect(html).toContain("$5,642,241");
    expect(html).toContain("Sonnet 5.5");
    expect(html).toContain("Portfolio DNA");
    expect(html).toContain("Be bold.");
  });
  it("leaves out After Hours with no extended kind", () => {
    const none = { ...figures, extended_kind: null };
    const s = { ...state, session: none } as PortfolioState;
    expect(renderToStaticMarkup(<DeskHeaderView summary={{ ...summary, session: none }} state={s} />)).not.toContain("After Hours");
  });
});

describe("DeskActionsView", () => {
  const actions = { analyzing: false, scanBusy: false, updateBusy: false, onAnalyze: () => {}, onScan: () => {}, onUpdate: () => {}, updatedAgo: "9m ago", scannedAgo: "2h ago" };
  it("offers Analyze, Buys Only, Sells Only, Update and Scan", () => {
    const html = renderToStaticMarkup(<DeskActionsView {...actions} />);
    for (const label of ["Analyze", "Buys Only", "Sells Only", "Update", "Scan", "9m ago", "2h ago"]) expect(html).toContain(label);
  });
  it("shows busy states and blocks a second press", () => {
    const html = renderToStaticMarkup(<DeskActionsView {...actions} analyzing scanBusy updateBusy />);
    expect(html).toContain("Analyzing…");
    expect(html).toContain("Scanning…");
    expect(html).toContain("Updating…");
    expect(html.match(/disabled=""/g)?.length).toBe(5);
  });
});

describe("deskTabOf", () => {
  const tab = (hash: string) => {
    const r = parseHash(hash);
    if (r.view !== "desk") throw new Error("not a desk");
    return deskTabOf(r);
  };
  it("gives every route a tab", () => {
    expect(tab(to.desk("max"))).toBe("holdings");
    expect(tab(to.position("max", "FRO"))).toBe("holdings");
    expect(tab(to.manualTrade("max", "buy"))).toBe("holdings");
    expect(tab(to.workspace("max", "watchlist"))).toBe("watchlist");
    expect(tab(to.workspace("max", "history"))).toBe("history");
    expect(tab(to.journal("max"))).toBe("journal");
    expect(tab(to.intelligence("max"))).toBe("intelligence");
    expect(tab(to.settings("max"))).toBe("settings");
    expect(tab(to.emergency("max"))).toBe("settings");
    expect(tab(to.commands("max"))).toBe("holdings");
  });
});
