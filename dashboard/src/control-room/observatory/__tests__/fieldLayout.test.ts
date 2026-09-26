import { describe, expect, it } from "vitest";
import { fieldLayout } from "../fieldLayout";

describe("responsive field composition", () => {
  it.each([[320, 340], [390, 400], [560, 376], [760, 320], [1366, 320], [1440, 600]])(
    "contains labels and the core at %i by %i",
    (width, height) => {
      const l = fieldLayout(width, height);
      const halfLabel = l.compact ? 38 : 52;
      expect(l.bookX - halfLabel).toBeGreaterThan(0);
      expect(l.bookX + halfLabel).toBeLessThan(width);
      expect(l.marketX(0) - (l.compact ? 32 : 45)).toBeGreaterThan(0);
      expect(l.cy - l.radius).toBeGreaterThan(0);
      expect(l.cy + l.radius).toBeLessThan(height - 80);
      const rows = Math.ceil(l.marketCount / l.marketColumns);
      for (let i = 1; i < rows; i++)
        expect(l.rowY(i, rows) - l.rowY(i - 1, rows)).toBeGreaterThanOrEqual(45);
      for (let i = 1; i < l.bookCount; i++)
        expect(l.rowY(i, l.bookCount) - l.rowY(i - 1, l.bookCount)).toBeGreaterThanOrEqual(45);
    },
  );
  it("reduces density for short and narrow windows", () => {
    expect(fieldLayout(390, 400).marketCount).toBeLessThan(fieldLayout(1440, 600).marketCount);
    expect(fieldLayout(1366, 320).bookCount).toBeLessThan(fieldLayout(1366, 700).bookCount);
  });
});
