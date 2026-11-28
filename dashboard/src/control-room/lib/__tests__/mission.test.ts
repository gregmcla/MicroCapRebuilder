import { describe, expect, it } from "vitest";
import { missionForDesk, missionModel, type MissionSprint, type MissionView } from "../mission";

const settings = { target_pct: 15, floor_pct: 10, on_target: "rearm", on_floor: "stop" };

function sprint(over: Partial<MissionSprint> = {}): MissionSprint {
  return {
    n: 1, started_at: "2026-11-28T09:22:24", start_equity: 100_000, target_equity: 115_000,
    floor_equity: 90_000, status: "running", hit_at: null, hit_equity: null, hit_source: null,
    closed_at: null, sessions: 8, days: 12, progress_pct: 33.3, capital_moved: 0, ...over,
  };
}

function view(over: Partial<MissionView> = {}): MissionView {
  return {
    enabled: true, status: "running", settings, equity: 105_000, positions: 3,
    can_restart: false, awaiting_rearm: false, current: sprint(), history: [], ...over,
  };
}

describe("missionModel", () => {
  it("shows nothing for a desk without the switch", () => {
    expect(missionModel({ enabled: false, status: "off" })).toBeNull();
    expect(missionForDesk(undefined, false, {})).toBeNull();
    expect(missionForDesk(undefined, true, {})).toBeNull();
  });

  it("running: progress, the bar and every fact", () => {
    const m = missionModel(view())!;
    expect(m.title).toBe("Sprint 1");
    expect(m.headline).toBe("33% of the way to the target");
    expect(m.note).toBe("Started Nov 28. $10,000 to go to the target, $15,000 above the floor.");
    expect(m.facts).toEqual([
      { label: "Start", value: "$100,000" },
      { label: "Target +15%", value: "$115,000" },
      { label: "Floor −10%", value: "$90,000" },
      { label: "Equity", value: "$105,000" },
      { label: "Days", value: "12" },
      { label: "Sessions", value: "8" },
    ]);
    expect(m.bar).toMatchObject({ startAt: 40, equityAt: 60, direction: "up" });
    expect(m.canRestart).toBe(false);
  });

  it("running below the start reads toward the floor", () => {
    const m = missionModel(view({ equity: 96_000, current: sprint({ progress_pct: -26.7 }) }))!;
    expect(m.headline).toBe("40% of the way down to the floor");
    expect(m.bar).toMatchObject({ equityAt: 24, direction: "down" });
  });

  it("running leaves a deposit out of the count", () => {
    const m = missionModel(view({ equity: 155_000, current: sprint({ capital_moved: 50_000, progress_pct: 33.3 }) }))!;
    expect(m.note).toBe(
      "Started Nov 28. $10,000 to go to the target, $15,000 above the floor. $50,000 deposited during the sprint is left out of the count.",
    );
    expect(m.bar?.equityAt).toBe(60);
  });

  it("won while still holding", () => {
    const m = missionModel(view({
      status: "won", equity: 114_000,
      current: sprint({ status: "won", hit_at: "2026-12-04T16:00:00", hit_equity: 115_400 }),
    }))!;
    expect(m.headline).toBe("Target reached");
    expect(m.note).toBe(
      "Sprint 1 reached its target on Dec 4 at $115,400. The desk sells every position and buys nothing. 3 positions left to sell. Sprint 2 starts at the first Analyze after the book is flat.",
    );
    expect(m.canRestart).toBe(false);
  });

  it("won and flat waits for the next Analyze, with no button", () => {
    const m = missionModel(view({
      status: "won", positions: 0, can_restart: true, awaiting_rearm: true,
      current: sprint({ status: "won", hit_at: "2026-12-04T16:00:00", hit_equity: 115_400 }),
    }))!;
    expect(m.note).toBe("Sprint 1 reached its target on Dec 4 at $115,400. The book is flat. Sprint 2 starts at the next Analyze.");
    expect(m.canRestart).toBe(false);
  });

  it("failed offers Restart with what it will do", () => {
    const m = missionModel(view({
      status: "failed", equity: 89_000, positions: 1, can_restart: true,
      current: sprint({ status: "failed", hit_at: "2026-12-08T16:00:00", hit_equity: 89_500, progress_pct: -73.3 }),
    }))!;
    expect(m.headline).toBe("Floor reached, mission stopped");
    expect(m.note).toBe(
      "Sprint 1 fell to its floor on Dec 8 at $89,500. The mission is stopped: the desk sells every position and buys nothing until you restart it. 1 position left to sell.",
    );
    expect(m.canRestart).toBe(true);
    expect(m.restartPrompt).toBe(
      "Start sprint 2 at the desk's current equity, about $89,000. Its target is +15% and its floor −10% from there.",
    );
    expect(m.bar?.equityAt).toBe(0);
  });

  it("no ledger yet says when sprint 1 starts", () => {
    const m = missionModel(view({ status: "no_ledger", current: sprint({ sessions: 0, days: 0 }) }))!;
    expect(m.headline).toBe("Starts at the next Analyze");
    expect(m.note).toBe(
      "Sprint 1 starts at the next Analyze from the desk's $100,000 starting capital, counted from Nov 28: target $115,000, floor $90,000.",
    );
    expect(m.facts.map((f) => f.label)).toEqual(["Start", "Target +15%", "Floor −10%", "Equity"]);
    expect(m.bar?.equityAt).toBeNull();
  });

  it("history lists past sprints", () => {
    const m = missionModel(view({
      current: sprint({ n: 2, start_equity: 115_400, target_equity: 132_710, floor_equity: 103_860 }),
      history: [sprint({ status: "won", hit_at: "2026-12-04T16:00:00", hit_equity: 115_400, sessions: 4 })],
    }))!;
    expect(m.history).toEqual([
      { key: "sprint-1", text: "Sprint 1 won in 4 sessions (Nov 28 to Dec 4): $100,000 to $115,400" },
    ]);
  });

  it("unavailable never blanks: it says so", () => {
    const m = missionModel({ enabled: true, status: "unavailable", error: "mission.json is not valid JSON" })!;
    expect(m.title).toBe("");
    expect(m.headline).toBe("Mission unavailable");
    expect(m.note).toBe(
      "The mission record could not be read. Analyze makes no sprint changes and proposes no buys until it is fixed.",
    );
    expect(m.detail).toBe("mission.json is not valid JSON");
    expect(m.bar).toBeNull();
    // A failed read on a mission desk shows the same.
    expect(missionForDesk(undefined, true, { mission: { enabled: true } })?.headline).toBe("Mission unavailable");
  });
});
