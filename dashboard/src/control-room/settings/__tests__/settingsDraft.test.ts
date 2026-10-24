import { describe, expect, it } from "vitest";
import { changesToSave, settingsChanges, switchValue, type FieldDef } from "../settingsDraft";

const fields: FieldDef[] = [
  { path: "ai_model", label: "Model", detail: "", kind: "text" },
  { path: "max_position_pct", label: "Position", detail: "", kind: "number", min: 0.1, max: 100 },
  { path: "universe.filters.min_price", label: "Price", detail: "", kind: "number", min: 0 },
];

describe("settings review draft", () => {
  it("does not invent edits or errors for a new desk missing optional fields", () => {
    expect(settingsChanges({ max_position_pct: 65 }, {}, fields)).toEqual([]);
    const changes = settingsChanges({ max_position_pct: 65 }, { max_position_pct: "64" }, fields);
    expect(changes.map(({ field, before, after, error }) => [field.path, before, after, error]))
      .toEqual([["max_position_pct", 65, 64, null]]);
  });

  it("does not serialize hidden null or missing controls even if a draft contains them", () => {
    expect(settingsChanges({ max_position_pct: null }, { max_position_pct: "50", ai_model: "" }, fields))
      .toEqual([]);
  });

  it("treats reverting an edit or equivalent numeric formatting as unchanged", () => {
    expect(settingsChanges({ max_position_pct: 65, ai_model: "gpt-5.6-sol" },
      { max_position_pct: "65.0", ai_model: "gpt-5.6-sol" }, fields)).toEqual([]);
  });

  it.each(["", "NaN", "Infinity", "-1", "101"])("blocks an invalid numeric edit: %s", (raw) => {
    const changes = settingsChanges({ max_position_pct: 65 }, { max_position_pct: raw }, fields);
    expect(changes).toHaveLength(1);
    expect(changes[0].error).toBeTruthy();
  });

  it("rejects clearing a zero-valued numeric field instead of treating blank as zero", () => {
    const changes = settingsChanges({ universe: { filters: { min_price: 0 } } },
      { "universe.filters.min_price": "" }, fields);
    expect(changes[0].error).toBe("Enter a finite number.");
  });

  it("retains validation on an explicitly cleared model", () => {
    const changes = settingsChanges({ ai_model: "gpt-5.6-sol" }, { ai_model: " " }, fields);
    expect(changes[0].error).toBe("This value cannot be empty.");
  });

  it("reviews nested edits without modifying the source config", () => {
    const config = { universe: { filters: { min_price: 2 } } };
    const changes = settingsChanges(config, { "universe.filters.min_price": "0.50" }, fields);
    expect(changes[0]).toMatchObject({ before: 2, after: 0.5, error: null });
    expect(config.universe.filters.min_price).toBe(2);
  });
});

describe("memory switch", () => {
  const memory: FieldDef = {
    path: "memory_enabled", paths: ["memory_enabled", "journal_enabled"],
    label: "Memory", detail: "", kind: "switch",
  };

  it("reads on when neither key is set, and off when either is false", () => {
    expect(switchValue({}, memory)).toBe(true);
    expect(switchValue({ memory_enabled: true, journal_enabled: true }, memory)).toBe(true);
    expect(switchValue({ memory_enabled: true, journal_enabled: false }, memory)).toBe(false);
    expect(switchValue({ memory_enabled: false }, memory)).toBe(false);
  });

  it("is never an edit until the switch is flipped", () => {
    expect(settingsChanges({}, {}, [memory])).toEqual([]);
    expect(settingsChanges({}, { memory_enabled: "true" }, [memory])).toEqual([]);
  });

  it("turning it off is one reviewable change", () => {
    const changes = settingsChanges({ memory_enabled: true }, { memory_enabled: "false" }, [memory]);
    expect(changes.map(({ before, after, error }) => [before, after, error])).toEqual([[true, false, null]]);
  });

  it("writes the same value to memory and journal when saved", () => {
    const changes = settingsChanges({ journal_enabled: false }, { memory_enabled: "true" }, [memory]);
    expect(changesToSave(changes)).toEqual({ memory_enabled: true, journal_enabled: true });
  });

  it("saves ordinary fields at their own nested path", () => {
    const changes = settingsChanges({ universe: { filters: { min_price: 2 } } },
      { "universe.filters.min_price": "3" }, fields);
    expect(changesToSave(changes)).toEqual({ universe: { filters: { min_price: 3 } } });
  });
});
