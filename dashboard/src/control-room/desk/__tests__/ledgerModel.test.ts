import { afterEach, describe, expect, it, vi } from "vitest";
import type { Position } from "../../../lib/types";
import { DEFAULT_SORT, loadSort, nextSort, saveSort, sortRows } from "../ledgerModel";

const row = (ticker: string, over: Partial<Position> = {}) =>
  ({
    ticker,
    market_value: 100,
    regular_session_change_pct: 0,
    extended_hours_change_pct: 0,
    unrealized_pnl_pct: 0,
    stop_distance_pct: 5,
    entry_date: "2026-10-01",
    ...over,
  }) as Position;

const names = (rows: Position[]) => rows.map((r) => r.ticker).join(" ");

describe("nextSort", () => {
  it("first click uses the natural direction", () => {
    expect(nextSort(DEFAULT_SORT, "reg")).toEqual({ key: "reg", dir: -1 });
    expect(nextSort(DEFAULT_SORT, "open")).toEqual({ key: "open", dir: -1 });
    expect(nextSort(DEFAULT_SORT, "pos")).toEqual({ key: "pos", dir: 1 });
    expect(nextSort(DEFAULT_SORT, "stop")).toEqual({ key: "stop", dir: 1 });
    expect(nextSort(DEFAULT_SORT, "held")).toEqual({ key: "held", dir: -1 });
  });
  it("second click reverses and there is no unsorted state", () => {
    const once = nextSort(DEFAULT_SORT, "reg");
    const twice = nextSort(once, "reg");
    expect(twice).toEqual({ key: "reg", dir: 1 });
    expect(nextSort(twice, "reg")).toEqual({ key: "reg", dir: -1 });
  });
});

describe("sortRows", () => {
  it("sorts percent columns by percent", () => {
    const rows = [row("A", { regular_session_change_pct: 1 }), row("B", { regular_session_change_pct: 3 }), row("C", { regular_session_change_pct: -2 })];
    expect(names(sortRows(rows, { key: "reg", dir: -1 }))).toBe("B A C");
    expect(names(sortRows(rows, { key: "reg", dir: 1 }))).toBe("C A B");
  });
  it("sorts names A to Z, nearest stop first, longest held first", () => {
    const rows = [
      row("B", { stop_distance_pct: 2, entry_date: "2026-10-20" }),
      row("A", { stop_distance_pct: 9, entry_date: "2026-09-01" }),
    ];
    expect(names(sortRows(rows, { key: "pos", dir: 1 }))).toBe("A B");
    expect(names(sortRows(rows, { key: "stop", dir: 1 }))).toBe("B A");
    expect(names(sortRows(rows, { key: "held", dir: -1 }))).toBe("A B");
  });
  it("keeps missing and failed quotes last in both directions", () => {
    const rows = [
      row("A", { regular_session_change_pct: undefined }),
      row("B", { regular_session_change_pct: 3 }),
      row("C", { regular_session_change_pct: 1 }),
      row("D", { regular_session_change_pct: 9 }),
    ];
    const failed = (p: Position) => p.ticker === "D";
    expect(names(sortRows(rows, { key: "reg", dir: -1 }, failed))).toBe("B C A D");
    expect(names(sortRows(rows, { key: "reg", dir: 1 }, failed))).toBe("C B A D");
  });
  it("does not change the input and breaks ties by name", () => {
    const rows = [row("B"), row("A")];
    expect(names(sortRows(rows, { key: "val", dir: -1 }))).toBe("A B");
    expect(names(rows)).toBe("B A");
  });
});

describe("loadSort and saveSort", () => {
  afterEach(() => vi.unstubAllGlobals());
  it("defaults to value, high to low", () => {
    vi.stubGlobal("localStorage", { getItem: () => null, setItem: () => {} });
    expect(loadSort()).toEqual({ key: "val", dir: -1 });
  });
  it("falls back to the default when storage throws", () => {
    vi.stubGlobal("localStorage", {
      getItem: () => {
        throw new Error("blocked");
      },
      setItem: () => {
        throw new Error("blocked");
      },
    });
    expect(loadSort()).toEqual(DEFAULT_SORT);
    expect(() => saveSort({ key: "reg", dir: 1 })).not.toThrow();
  });
  it("ignores a saved value it does not recognise", () => {
    vi.stubGlobal("localStorage", { getItem: () => '{"key":"nope","dir":3}', setItem: () => {} });
    expect(loadSort()).toEqual(DEFAULT_SORT);
  });
  it("restores a saved sort", () => {
    vi.stubGlobal("localStorage", { getItem: () => '{"key":"reg","dir":1}', setItem: () => {} });
    expect(loadSort()).toEqual({ key: "reg", dir: 1 });
  });
});
