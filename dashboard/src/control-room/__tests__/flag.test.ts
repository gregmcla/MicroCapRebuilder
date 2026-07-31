import { describe, expect, it } from "vitest";
import { resolveUiMode } from "../flag";

describe("Control Room UI selection", () => {
  it("defaults to Control Room without an explicit selection", () => {
    expect(resolveUiMode(null, null)).toBe("control");
  });

  it("keeps an explicit classic fallback selection", () => {
    expect(resolveUiMode(null, "classic")).toBe("classic");
  });

  it("lets the query parameter override persisted state", () => {
    expect(resolveUiMode("control", "classic")).toBe("control");
    expect(resolveUiMode("classic", "control")).toBe("classic");
  });

  it("ignores unknown query values", () => {
    expect(resolveUiMode("future", null)).toBe("control");
  });
});
