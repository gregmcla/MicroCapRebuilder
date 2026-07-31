import { describe, expect, it } from "vitest";
import { resolveUiMode } from "../flag";

describe("Control Room UI selection", () => {
  it("defaults to Control Room without an explicit selection", () => {
    expect(resolveUiMode(null, null)).toBe("control");
  });

  it("does not let an old persisted Classic choice override cutover", () => {
    expect(resolveUiMode(null, "classic")).toBe("control");
  });

  it("lets the query parameter override persisted state", () => {
    expect(resolveUiMode("control", "classic")).toBe("control");
    expect(resolveUiMode("classic", "control")).toBe("classic");
  });

  it("ignores unknown query values", () => {
    expect(resolveUiMode("future", null)).toBe("control");
  });
});
