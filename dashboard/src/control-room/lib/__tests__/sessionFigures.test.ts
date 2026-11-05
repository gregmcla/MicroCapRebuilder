import { describe, expect, it } from "vitest";
import type { SessionFigures } from "../../../lib/types";
import { extendedLabel, moveTone, sessionFiguresOf, sessionLabel } from "../sessionFigures";

const base: SessionFigures = {
  session_date: "2026-11-04",
  is_today: true,
  regular_pnl: 100,
  regular_pct: 1,
  extended_pnl: 50,
  extended_pct: 0.5,
  extended_kind: "after_hours",
};

describe("sessionLabel", () => {
  it("says Today when the session is today", () => {
    expect(sessionLabel(base)).toBe("Today");
  });
  it("names the weekday otherwise, never the word session", () => {
    expect(sessionLabel({ ...base, is_today: false })).toBe("Wed");
  });
  it("falls back to Today with no date", () => {
    expect(sessionLabel({ ...base, is_today: false, session_date: null })).toBe("Today");
  });
});

describe("extendedLabel", () => {
  it("reads in Title Case", () => {
    expect(extendedLabel(base)).toBe("After Hours");
    expect(extendedLabel({ ...base, extended_kind: "pre_market" })).toBe("Pre-Market");
  });
  it("is null with no extended move", () => {
    expect(extendedLabel({ ...base, extended_kind: null })).toBeNull();
  });
});

describe("moveTone", () => {
  it("is neutral when the value rounds to zero, never red", () => {
    expect(moveTone(-0.004)).toBe("flat");
    expect(moveTone(0.004)).toBe("flat");
  });
  it("follows the sign otherwise", () => {
    expect(moveTone(0.01)).toBe("pos");
    expect(moveTone(-0.01)).toBe("neg");
  });
  it("uses the shown precision", () => {
    expect(moveTone(0.04, 1)).toBe("flat");
    expect(moveTone(0.05, 1)).toBe("pos");
  });
});

describe("sessionFiguresOf", () => {
  it("uses the served block when present", () => {
    expect(sessionFiguresOf({ session: base, equity: 1, regular: 0, extended: 0 })).toBe(base);
  });
  it("builds Today from the older fields when the block is missing", () => {
    const f = sessionFiguresOf({ equity: 10150, regular: 100, extended: 50, status: "after_hours" });
    expect(f.regular_pnl).toBe(100);
    expect(f.regular_pct).toBeCloseTo(1);
    expect(f.extended_kind).toBe("after_hours");
    expect(f.is_today).toBe(true);
  });
  it("shows no extended line during regular hours from the older fields", () => {
    expect(sessionFiguresOf({ equity: 1000, regular: 10, extended: 0, status: "regular_hours" }).extended_kind).toBeNull();
  });
});
