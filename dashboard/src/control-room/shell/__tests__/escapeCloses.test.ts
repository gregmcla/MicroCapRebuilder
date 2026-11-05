import { describe, expect, it } from "vitest";
import { escapeCloses } from "../escapeCloses";

describe("escapeCloses", () => {
  it("closes a sheet on the phone", () => {
    expect(escapeCloses({ phone: true, closeVisible: true })).toBe(true);
  });
  it("closes the side column on desktop, where Close shows", () => {
    expect(escapeCloses({ phone: false, closeVisible: true })).toBe(true);
  });
  it("never leaves a desktop page, so it cannot throw away unsaved edits", () => {
    expect(escapeCloses({ phone: false, closeVisible: false })).toBe(false);
  });
});
