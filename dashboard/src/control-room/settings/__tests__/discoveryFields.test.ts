import { describe, expect, it } from "vitest";
import { GROUPS } from "../settingsGroups";
import { changesToSave, settingsChanges } from "../settingsDraft";

const discovery = GROUPS.find((g) => g.id === "discovery")!.fields;

describe("discovery settings fields", () => {
  it("show the value the scan enforces, not the universe.filters copy", () => {
    // Asymmetric: the scan enforces 100,000 shares a day while universe.filters says 1,000.
    const config = {
      discovery: { filters: { min_avg_volume: 100000 } },
      universe: { filters: { min_avg_volume: 1000 } },
    };
    const field = discovery.find((f) => f.label === "Minimum average volume")!;
    expect(field.path).toBe("discovery.filters.min_avg_volume");
    const changes = settingsChanges(config, { [field.path]: "50000" }, discovery);
    expect(changes).toHaveLength(1);
    expect(changes[0].before).toBe(100000);
  });

  it("save the scan key and the matching ETF-source key together", () => {
    const config = { discovery: { filters: { min_price: 0.1 } }, universe: { filters: { min_price: 0.1 } } };
    const changes = settingsChanges(config, { "discovery.filters.min_price": "1" }, discovery);
    expect(changesToSave(changes)).toEqual({
      discovery: { filters: { min_price: 1 } },
      universe: { filters: { min_price: 1 } },
    });
  });

  it("reject a zero minimum price, which the scan reads as $5", () => {
    const config = { discovery: { filters: { min_price: 2 } } };
    const changes = settingsChanges(config, { "discovery.filters.min_price": "0" }, discovery);
    expect(changes[0].error).toBe("Minimum 0.01.");
  });

  it("no field still binds only universe.filters", () => {
    expect(discovery.every((f) => f.path.startsWith("discovery.filters."))).toBe(true);
  });
});
