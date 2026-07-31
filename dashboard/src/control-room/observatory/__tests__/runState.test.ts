import { describe, expect, it } from "vitest";
import { pendingPacketMatches, progressBelongsToLaunch } from "../runState";

describe("Observatory launch truth gate", () => {
  it("rejects the previous progress document while a new run starts", () => {
    expect(progressBelongsToLaunch("2026-07-31T12:03:41.100", 1785513822000)).toBe(false);
    expect(progressBelongsToLaunch("2026-07-31T12:03:42.250", 1785513822000)).toBe(true);
  });

  it("accepts recorded routes without a launch timestamp", () => {
    expect(progressBelongsToLaunch("2026-07-31T12:03:41", null)).toBe(true);
  });

  it("requires the pending packet from the completed trace", () => {
    expect(pendingPacketMatches({ trace_id: "old" }, "new", true)).toBe(false);
    expect(pendingPacketMatches({ trace_id: "new" }, "new", true)).toBe(true);
    expect(pendingPacketMatches({ pending: false }, "new", true)).toBe(false);
  });
});
