import { describe, expect, it } from "vitest";
import { settingsChanges, type FieldDef } from "../settingsDraft";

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
