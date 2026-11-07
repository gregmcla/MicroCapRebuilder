import { describe, expect, it } from "vitest";
import type { PortfolioState, PortfolioSummary, Position } from "../../../lib/types";
import type { Obligation } from "../../lib/types";
import { buildSceneDesks, byRealMove, deskColors, deskSignalText, nextMove, ringOrder, sessionLabel } from "../model";
import { readWorldSwitch, worldHandles } from "../worldSwitch";

const pos = (o: Partial<Position>): Position =>
  ({ ticker: "AAA", shares: 10, avg_cost_basis: 100, current_price: 90, market_value: 900, unrealized_pnl: -100, unrealized_pnl_pct: -10, stop_loss: 88, take_profit: 120, entry_date: "2026-11-01", ...o }) as Position;
const desk = (o: Partial<PortfolioSummary>): PortfolioSummary =>
  ({ id: "max", name: "MAX", equity: 1000, cash: 100, day_pnl: 5, status: "active", num_positions: 1, all_time_pnl: 10, ...o }) as PortfolioSummary;
const state = (positions: Position[]) => ({ positions }) as unknown as PortfolioState;
const obl = (o: Partial<Obligation>): Obligation =>
  ({ kind: "degraded_scan", portfolio_id: "max", name: "MAX", age_s: 0, headline: "SCAN DEGRADED · 1/2", detail: "", ...o }) as Obligation;
const links = { review: (i: string) => `r/${i}`, analyze: (i: string) => `a/${i}`, desk: (i: string) => `d/${i}` };

describe("desk colors and order", () => {
  it("keeps known desks' colors and gives new desks distinct spares", () => {
    const c = deskColors(["max", "new-a", "new-b"]);
    expect(c.get("max")?.[0]).toBe("#E9B44C");
    expect(c.get("new-a")?.[0]).not.toBe(c.get("new-b")?.[0]);
  });
  it("keeps the ring order stable and puts unknown desks last", () => {
    expect(ringOrder([{ id: "zzz" }, { id: "max2" }, { id: "max" }]).map((d) => d.id)).toEqual(["max", "max2", "zzz"]);
  });
});

describe("desk signal", () => {
  it("puts waiting trades ahead of problems", () => {
    const o = [obl({}), obl({ kind: "pending_batch" })];
    expect(deskSignalText("max", o, undefined, undefined)).toBe("Trades To Review");
  });
  it("cleans a problem headline", () => {
    expect(deskSignalText("max", [obl({})], undefined, undefined)).toBe("Scan Degraded");
  });
  it("names a losing position near its stop and stays quiet otherwise", () => {
    expect(deskSignalText("max", [], undefined, state([pos({ current_price: 89, stop_loss: 88 })]))).toMatch(/^AAA .*From Stop$/);
    expect(deskSignalText("max", [], undefined, state([pos({ current_price: 200, stop_loss: 88, unrealized_pnl: 10 })]))).toBeNull();
  });
  it("uses the operative stop", () => {
    const s = buildSceneDesks([desk({})], new Map([["max", state([pos({ stop_loss: 50, effective_stop: 80 })])]]), new Map(), [], new Map());
    expect(s[0].positions[0].stop).toBe(80);
  });
  it("marks paused desks and doesn't signal them", () => {
    const s = buildSceneDesks([desk({ status: "paused" })], new Map([["max", state([pos({ current_price: 89 })])]]), new Map(), [obl({})], new Map());
    expect(s[0]).toMatchObject({ dim: true, note: "Paused", signal: null });
  });
});

describe("next move", () => {
  it("is quiet when nothing needs attention", () => {
    expect(nextMove([desk({})], new Map(), [], links)).toEqual({ text: "Nothing needs you", action: null, href: null });
  });
  it("orders review, then running, then the worst stop", () => {
    const st = new Map([["max", state([pos({ current_price: 89, stop_loss: 88 })])]]);
    expect(nextMove([desk({})], st, [], links).href).toBe("d/max");
    expect(nextMove([desk({})], st, [obl({ kind: "analysis_running" })], links).href).toBe("a/max");
    expect(nextMove([desk({})], st, [obl({ kind: "analysis_running" }), obl({ kind: "pending_batch" })], links).href).toBe("r/max");
  });
});

describe("session label", () => {
  it("tells after hours from closed", () => {
    expect(sessionLabel("AFTER_HOURS")).toBe("After Hours");
    expect(sessionLabel("WEEKEND")).toBe("Market Closed");
    expect(sessionLabel(undefined)).toBe("");
  });
});

describe("the view switch", () => {
  it("stays off unless asked for and only claims routes it can show", () => {
    expect(readWorldSwitch("?world=0")).toBe(false);
    expect(readWorldSwitch("")).toBe(false);
    expect(readWorldSwitch("?world=1")).toBe(true);
    expect(readWorldSwitch("?world=0")).toBe(false);
    expect(worldHandles({ view: "fleet", panel: null })).toBe(true);
    expect(worldHandles({ view: "fleet", panel: "manage" })).toBe(true);
    expect(worldHandles({ view: "operations", pid: null })).toBe(true);
    expect(worldHandles({ view: "review", pid: "max", state: null, mode: "full" })).toBe(true);
    expect(worldHandles({ view: "observatory", pid: "max", phase: null, mode: "full", launchMs: null })).toBe(true);
    expect(worldHandles({ view: "parity" })).toBe(false);
  });
});

describe("byRealMove", () => {
  it("runs from the biggest gain to the biggest loss, with unknown moves in the middle", () => {
    const list = [{ t: "A", move: -4 }, { t: "B", move: null }, { t: "C", move: 9 }, { t: "D", move: 1 }];
    expect(byRealMove(list).map((x) => x.t)).toEqual(["C", "D", "B", "A"]);
    expect(list[0].t).toBe("A");
  });
});
