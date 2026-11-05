import { describe, expect, it } from "vitest";
import {
  APPROVED_CAPABILITY_IDS,
  CONTROL_ROOM_CAPABILITIES,
  capabilityCounts,
} from "../capabilities";

describe("Control Room capability parity manifest", () => {
  it("tracks every approved capability exactly once", () => {
    const ids = CONTROL_ROOM_CAPABILITIES.map((item) => item.id);
    expect(new Set(ids).size).toBe(ids.length);
    expect([...ids].sort()).toEqual([...APPROVED_CAPABILITY_IDS].sort());
  });

  it("makes Ask GScott the only excluded functional capability", () => {
    const excluded = CONTROL_ROOM_CAPABILITIES.filter((item) => item.status === "excluded");
    expect(excluded).toEqual([
      expect.objectContaining({
        id: "ask-gscott",
        destination: null,
      }),
    ]);
  });

  it("gives every retained capability a destination and implementation stage", () => {
    const retained = CONTROL_ROOM_CAPABILITIES.filter((item) => item.status !== "excluded");
    expect(retained.every((item) => item.destination && item.stage)).toBe(true);
  });

  it("reports totals without losing manifest rows", () => {
    const counts = capabilityCounts(CONTROL_ROOM_CAPABILITIES);
    expect(Object.values(counts).reduce((sum, count) => sum + count, 0)).toBe(
      CONTROL_ROOM_CAPABILITIES.length,
    );
    expect(counts.live).toBe(CONTROL_ROOM_CAPABILITIES.length - 1);
    expect(counts.shell).toBe(0);
    expect(counts.planned).toBe(0);
    expect(counts.excluded).toBe(1);
  });
});
