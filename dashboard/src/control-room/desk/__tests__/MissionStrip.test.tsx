import { renderToStaticMarkup } from "react-dom/server";
import { beforeEach, describe, expect, it, vi } from "vitest";
import type { MissionView } from "../../lib/mission";
import MissionStrip from "../MissionStrip";
import MissionPanel, { MissionLine } from "../../world/sections/MissionPanel";

// Both desk views render the mission from the same hook; each test sets what it returns.
let query: { data?: MissionView; isError: boolean } = { isError: false };

vi.mock("../../lib/hooks", () => ({
  useMission: () => query,
  useMissionRestart: () => ({ isPending: false, isError: false, mutate: () => {}, reset: () => {} }),
}));

const text = (html: string) => html.replace(/<[^>]+>/g, " ").replace(/\s+/g, " ").trim();

const failed: MissionView = {
  enabled: true, status: "failed", equity: 89_000, positions: 2, can_restart: true, awaiting_rearm: false,
  settings: { target_pct: 15, floor_pct: 10, on_target: "rearm", on_floor: "stop" },
  current: {
    n: 1, started_at: "2026-11-28T09:22:24", start_equity: 100_000, target_equity: 115_000, floor_equity: 90_000,
    status: "failed", hit_at: "2026-12-08T16:00:00", hit_equity: 89_500, closed_at: null, sessions: 7, days: 10,
    progress_pct: -73.3, capital_moved: 0,
  },
  history: [],
};

describe("mission on both desk views", () => {
  beforeEach(() => {
    query = { isError: false };
  });

  it("renders nothing on a desk without the switch, in both views", () => {
    query = { data: { enabled: false, status: "off" }, isError: false };
    expect(renderToStaticMarkup(<MissionStrip pid="d" />)).toBe("");
    expect(renderToStaticMarkup(<MissionPanel pid="d" />)).toBe("");
    expect(renderToStaticMarkup(<MissionLine pid="d" />)).toBe("");
    // A failed read on a desk that never turned it on also shows nothing.
    query = { isError: true };
    expect(renderToStaticMarkup(<MissionStrip pid="d" config={{}} />)).toBe("");
  });

  it("failed: the same words and a Restart in both views", () => {
    query = { data: failed, isError: false };
    const classic = text(renderToStaticMarkup(<MissionStrip pid="d" />));
    const world = text(renderToStaticMarkup(<MissionPanel pid="d" />));
    const note = "Sprint 1 fell to its floor on Dec 8 at $89,500. The mission is stopped: the desk sells every position and buys nothing until you restart it. 2 positions left to sell.";
    expect(classic).toContain("Mission Sprint 1 Floor reached, mission stopped");
    expect(world).toContain("Mission, Sprint 1 Floor reached, mission stopped");
    expect(classic).toContain(note);
    expect(world).toContain(note);
    expect(classic).toContain("Restart mission…");
    expect(world).toContain("Restart Mission…");
    expect(text(renderToStaticMarkup(<MissionLine pid="d" />))).toBe("Sprint 1: Floor reached, mission stopped");
  });

  it("unavailable says it once, never blank, in both views", () => {
    query = { isError: true };
    const config = { mission: { enabled: true } };
    const classic = text(renderToStaticMarkup(<MissionStrip pid="d" config={config} />));
    const world = text(renderToStaticMarkup(<MissionPanel pid="d" config={config} />));
    for (const shown of [classic, world]) {
      expect(shown.startsWith("Mission unavailable The mission record could not be read.")).toBe(true);
      expect(shown.match(/Mission unavailable/g)).toHaveLength(1);
      expect(shown).not.toContain("Restart");
    }
    expect(text(renderToStaticMarkup(<MissionLine pid="d" config={config} />))).toBe("Mission unavailable");
  });
});
