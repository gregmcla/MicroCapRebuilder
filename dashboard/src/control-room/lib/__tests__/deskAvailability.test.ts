import { describe, expect, it } from "vitest";
import type { PortfolioMeta } from "../../../lib/types";
import { deskNotice } from "../deskAvailability";

const meta = (id: string, name: string, status: PortfolioMeta["status"]) => ({ id, name, status }) as PortfolioMeta;
const registry = [meta("unloved", "Unloved Microcap Cash Cows", "paused"), meta("old", "Old Desk", "retired"), meta("max", "MAX", "active")];

describe("A desk with no live book", () => {
  it("names a paused desk and says it is paused, never 'unknown portfolio'", () => {
    const n = deskNotice("unloved", registry);
    expect(n.state).toBe("paused");
    expect(n.name).toBe("Unloved Microcap Cash Cows");
    expect(n.title).toBe("Unloved Microcap Cash Cows is paused");
    expect(n.lead).toContain("resume it from Fleet");
    expect(`${n.title} ${n.lead}`.toLowerCase()).not.toContain("unknown");
  });

  it("says a retired desk is retired, and only an id the registry lacks reads as not found", () => {
    expect(deskNotice("old", registry).title).toBe("Old Desk is retired");
    const gone = deskNotice("ghost", registry);
    expect(gone.state).toBe("unknown");
    expect(gone.lead).toContain("ghost");
  });
});
