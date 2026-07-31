import { describe, expect, it } from "vitest";
import { parseHash, to } from "../../router";

describe("hash router — Phase 4 capability map", () => {
  it("defaults to fleet", () => {
    expect(parseHash("")).toEqual({ view: "fleet", panel: null, section: null });
    expect(parseHash("#/fleet")).toEqual({ view: "fleet", panel: null, section: null });
    expect(parseHash("#/garbage")).toEqual({ view: "fleet", panel: null, section: null });
  });

  it("parses Fleet briefing, analytic sections, and management", () => {
    expect(parseHash("#/fleet/briefing")).toEqual({
      view: "fleet",
      panel: "briefing",
      section: "summary",
    });
    expect(parseHash("#/fleet/briefing/performance")).toEqual({
      view: "fleet",
      panel: "briefing",
      section: "performance",
    });
    expect(parseHash("#/fleet/briefing/exposure")).toEqual({
      view: "fleet",
      panel: "briefing",
      section: "exposure",
    });
    expect(parseHash("#/fleet/briefing/learning")).toEqual({
      view: "fleet",
      panel: "briefing",
      section: "learning",
    });
    expect(parseHash("#/fleet/manage")).toEqual({
      view: "fleet",
      panel: "manage",
      section: null,
    });
  });

  it("parses portfolio workspaces, journal, and position selection", () => {
    expect(parseHash("#/portfolio/max2")).toEqual({
      view: "desk",
      deskId: "max2",
      workspace: "positions",
      panel: null,
      intelligenceSection: null,
      intelligenceTicker: null,
      intelligenceTrace: null,
      position: null,
      journalVersion: null,
      manualSide: null,
      manualTicker: null,
    });
    expect(parseHash("#/portfolio/max2/watchlist?position=DLNG")).toEqual({
      view: "desk",
      deskId: "max2",
      workspace: "watchlist",
      panel: null,
      intelligenceSection: null,
      intelligenceTicker: null,
      intelligenceTrace: null,
      position: "DLNG",
      journalVersion: null,
      manualSide: null,
      manualTicker: null,
    });
    expect(parseHash("#/portfolio/max2/history")).toEqual({
      view: "desk",
      deskId: "max2",
      workspace: "history",
      panel: null,
      intelligenceSection: null,
      intelligenceTicker: null,
      intelligenceTrace: null,
      position: null,
      journalVersion: null,
      manualSide: null,
      manualTicker: null,
    });
    expect(parseHash("#/portfolio/max2/journal")).toEqual({
      view: "desk",
      deskId: "max2",
      workspace: "positions",
      panel: "journal",
      intelligenceSection: null,
      intelligenceTicker: null,
      intelligenceTrace: null,
      position: null,
      journalVersion: null,
      manualSide: null,
      manualTicker: null,
    });
    expect(parseHash("#/portfolio/max2/journal?version=2026-07-29T08%3A34%3A56")).toMatchObject({
      panel: "journal",
      journalVersion: "2026-07-29T08:34:56",
    });
  });

  it("parses each Intelligence section without an Ask GScott route", () => {
    expect(parseHash("#/portfolio/max2/intelligence/snapshot")).toMatchObject({
      panel: "intelligence",
      intelligenceSection: "snapshot",
    });
    expect(parseHash("#/portfolio/max2/intelligence/learning")).toMatchObject({
      panel: "intelligence",
      intelligenceSection: "learning",
    });
    expect(parseHash("#/portfolio/max2/intelligence/record")).toMatchObject({
      panel: "intelligence",
      intelligenceSection: "record",
    });
    expect(
      parseHash(
        "#/portfolio/max2/intelligence/learning?ticker=HEI-A&trace=max2_20260729_083047_81c5",
      ),
    ).toMatchObject({
      panel: "intelligence",
      intelligenceSection: "learning",
      intelligenceTicker: "HEI-A",
      intelligenceTrace: "max2_20260729_083047_81c5",
    });
    expect(
      to.intelligence("max2", "record", {
        ticker: "HEI-A",
        trace: "max2_20260729_083047_81c5",
      }),
    ).toBe(
      "#/portfolio/max2/intelligence/record?ticker=HEI-A&trace=max2_20260729_083047_81c5",
    );
    expect(parseHash("#/portfolio/max2/intelligence/gscott")).toEqual({
      view: "fleet",
      panel: null,
      section: null,
    });
  });

  it("keeps legacy desk aliases readable", () => {
    expect(parseHash("#/desk/max2")).toMatchObject({
      view: "desk",
      deskId: "max2",
      workspace: "positions",
    });
    expect(parseHash("#/desk/max2/journal")).toMatchObject({
      view: "desk",
      deskId: "max2",
      panel: "journal",
    });
  });

  it("review with QA state passthrough", () => {
    expect(parseHash("#/review/max2")).toEqual({ view: "review", pid: "max2", state: null, mode: "full" });
    expect(parseHash("#/review/max2?state=closed")).toEqual({ view: "review", pid: "max2", state: "closed", mode: "full" });
    expect(parseHash("#/review/max2?mode=buys_only")).toEqual({
      view: "review",
      pid: "max2",
      state: null,
      mode: "buys_only",
    });
  });
  it("observatory with phase stills", () => {
    expect(parseHash("#/observatory/max2?phase=debrief")).toEqual({
      view: "observatory",
      pid: "max2",
      phase: "debrief",
      mode: "full",
      launchMs: null,
    });
    expect(parseHash("#/observatory/max2?mode=sells_only")).toEqual({
      view: "observatory",
      pid: "max2",
      phase: null,
      mode: "sells_only",
      launchMs: null,
    });
    expect(parseHash("#/observatory/max2?phase=launching&launch=1785528320123")).toEqual({
      view: "observatory",
      pid: "max2",
      phase: "launching",
      mode: "full",
      launchMs: 1785528320123,
    });
  });

  it("parses protected portfolio command routes", () => {
    expect(parseHash("#/portfolio/max2/commands")).toMatchObject({
      view: "desk",
      deskId: "max2",
      panel: "commands",
    });
    expect(parseHash("#/portfolio/max2/manual?side=sell&ticker=HEI-A")).toMatchObject({
      panel: "manual",
      manualSide: "sell",
      manualTicker: "HEI-A",
    });
    expect(parseHash("#/portfolio/max2/settings")).toMatchObject({ panel: "settings" });
    expect(parseHash("#/portfolio/max2/emergency")).toMatchObject({ panel: "emergency" });
  });

  it("parses global and portfolio-scoped Operations routes", () => {
    expect(parseHash("#/operations")).toEqual({ view: "operations", pid: null });
    expect(parseHash("#/operations/max2")).toEqual({ view: "operations", pid: "max2" });
  });

  it("generates canonical Phase 4 routes", () => {
    expect(to.fleetBriefing()).toBe("#/fleet/briefing");
    expect(to.fleetBriefing("learning")).toBe("#/fleet/briefing/learning");
    expect(to.fleetManage).toBe("#/fleet/manage");
    expect(to.watchlist("max 2")).toBe("#/portfolio/max%202/watchlist");
    expect(to.history("max2")).toBe("#/portfolio/max2/history");
    expect(to.journal("max2")).toBe("#/portfolio/max2/journal");
    expect(to.journal("max2", "2026-07-29T08:34:56")).toBe(
      "#/portfolio/max2/journal?version=2026-07-29T08%3A34%3A56",
    );
    expect(to.intelligence("max2", "record")).toBe("#/portfolio/max2/intelligence/record");
    expect(to.position("max2", "DLNG", "watchlist")).toBe(
      "#/portfolio/max2/watchlist?position=DLNG",
    );
    expect(to.operations("max2")).toBe("#/operations/max2");
    expect(to.commands("max2")).toBe("#/portfolio/max2/commands");
    expect(to.manualTrade("max2", "buy", "HEI-A")).toBe(
      "#/portfolio/max2/manual?side=buy&ticker=HEI-A",
    );
    expect(to.settings("max2")).toBe("#/portfolio/max2/settings");
    expect(to.emergency("max2")).toBe("#/portfolio/max2/emergency");
    expect(to.observatory("max2", undefined, "buys_only")).toBe(
      "#/observatory/max2?mode=buys_only",
    );
    expect(to.observatory("max2", "launching", "full", 1785528320123)).toBe(
      "#/observatory/max2?phase=launching&launch=1785528320123",
    );
    expect(to.review("max2", undefined, "sells_only")).toBe(
      "#/review/max2?mode=sells_only",
    );
  });
});
