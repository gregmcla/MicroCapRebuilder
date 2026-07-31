import { readdirSync, readFileSync } from "node:fs";
import { extname, join } from "node:path";
import { fileURLToPath } from "node:url";
import { describe, expect, it } from "vitest";
import { parseHash, to } from "../../router";

function sourceFiles(directory: string): string[] {
  return readdirSync(directory, { withFileTypes: true }).flatMap((entry) => {
    const path = join(directory, entry.name);
    if (entry.isDirectory()) {
      return entry.name === "__tests__" ? [] : sourceFiles(path);
    }
    return [".ts", ".tsx"].includes(extname(path)) ? [path] : [];
  });
}

describe("Control Room intelligence exclusions", () => {
  it("has no audit-chat route, label, component, or API call", () => {
    const controlRoom = fileURLToPath(new URL("../..", import.meta.url));
    const source = sourceFiles(controlRoom)
      .map((file) => readFileSync(file, "utf8"))
      .join("\n");
    expect(source).not.toMatch(/Ask GScott/i);
    expect(source).not.toMatch(/AuditChat/);
    expect(source).not.toMatch(/getAuditBrief/);
    expect(source).not.toMatch(/postIntelligenceChat/);
    expect(source).not.toMatch(/intelligence-chat/);
    expect("gscott" in to).toBe(false);
    expect(parseHash("#/portfolio/max2/intelligence/gscott")).toEqual({
      view: "fleet",
      panel: null,
      section: null,
    });
  });
});
