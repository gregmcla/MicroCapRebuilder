import { describe, expect, it } from "vitest";
import { PROMPT_ONLY_KEYS, changesToSave, inactiveNote, savesWithRescan, settingsChanges, switchValue, type FieldDef } from "../settingsDraft";
import { RISK_CONTROL_FIELDS } from "../riskControls";
import { GROUPS } from "../settingsGroups";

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

describe("holdings limit", () => {
  const limit: FieldDef = {
    path: "max_positions", label: "Maximum positions", detail: "", kind: "limit", min: 1, max: 998,
    writes: (after) =>
      after == null
        ? { max_positions: null, enforce_max_positions: false, "constraint_enforcement.max_positions": "disabled" }
        : { max_positions: after, enforce_max_positions: true, "constraint_enforcement.max_positions": "hard" },
  };

  it("sets a limit on a desk with none, turning its enforcement on together", () => {
    const changes = settingsChanges({ max_positions: null }, { max_positions: "8" }, [limit]);
    expect(changes).toMatchObject([{ before: null, after: 8, error: null }]);
    expect(changesToSave(changes)).toEqual({
      max_positions: 8,
      enforce_max_positions: true,
      constraint_enforcement: { max_positions: "hard" },
    });
  });

  it("clears a limit when the field is emptied", () => {
    const changes = settingsChanges({ max_positions: 5 }, { max_positions: " " }, [limit]);
    expect(changesToSave(changes)).toEqual({
      max_positions: null,
      enforce_max_positions: false,
      constraint_enforcement: { max_positions: "disabled" },
    });
  });

  it("reads the legacy 999 as no limit and leaves an untouched blank alone", () => {
    expect(settingsChanges({ max_positions: 999 }, { max_positions: "" }, [limit])).toEqual([]);
    expect(settingsChanges({}, {}, [limit])).toEqual([]);
  });

  it.each(["0", "2.5", "999", "abc"])("blocks an invalid limit: %s", (raw) => {
    const changes = settingsChanges({ max_positions: null }, { max_positions: raw }, [limit]);
    expect(changes[0].error).toBeTruthy();
  });
});

describe("maximum loss at stop", () => {
  const loss: FieldDef = {
    path: "max_loss_at_stop_pct", label: "Loss", detail: "", kind: "number", min: 0.01, max: 100,
    writes: (after) => ({ max_loss_at_stop_pct: after, max_loss_at_stop_source: "explicit" }),
  };

  it("marks an edited loss cap as explicitly set", () => {
    const changes = settingsChanges({ max_loss_at_stop_pct: 2.75 }, { max_loss_at_stop_pct: "3" }, [loss]);
    expect(changesToSave(changes)).toEqual({ max_loss_at_stop_pct: 3, max_loss_at_stop_source: "explicit" });
  });
});

describe("PM model", () => {
  const model: FieldDef = {
    path: "ai_model",
    label: "PM model",
    detail: "",
    kind: "model",
    fallback: "claude-opus-4-8",
    options: [
      { value: "claude-opus-4-8", label: "Claude Opus 4.8" },
      { value: "gpt-6.1-sol", label: "GPT-6.1 Sol" },
    ],
    writes: (after) => ({ ai_model: after, ai_provider: String(after).startsWith("gpt-") ? "openai" : "anthropic" }),
  };

  it("reads a desk without ai_model as the default and saves the provider with the model", () => {
    const changed = settingsChanges({}, { ai_model: "gpt-6.1-sol" }, [model]);
    expect(changed).toHaveLength(1);
    expect(changed[0].before).toBe("claude-opus-4-8");
    expect(changesToSave(changed)).toEqual({ ai_model: "gpt-6.1-sol", ai_provider: "openai" });
  });

  it("is not a change when the default is picked for a desk already on it", () => {
    expect(settingsChanges({}, { ai_model: "claude-opus-4-8" }, [model])).toEqual([]);
  });

  it("refuses a model outside the list", () => {
    expect(settingsChanges({}, { ai_model: "gpt-9" }, [model])[0].error).toMatch(/Choose a model/);
  });
});

describe("market regime switch", () => {
  const field: FieldDef = { path: "regime.enabled", label: "Market Regime", detail: "", kind: "switch" };

  it("reads on for a desk that has never set it, and off only when explicitly false", () => {
    expect(switchValue({}, field)).toBe(true);
    expect(switchValue({ regime: { enabled: true } }, field)).toBe(true);
    expect(switchValue({ regime: { enabled: false } }, field)).toBe(false);
  });

  it("is no edit until flipped, and flipping off writes the nested key", () => {
    expect(settingsChanges({}, {}, [field])).toEqual([]);
    const changes = settingsChanges({}, { "regime.enabled": "false" }, [field]);
    expect(changesToSave(changes)).toEqual({ regime: { enabled: false } });
  });
});

describe("risk control switches", () => {
  const field = (path: string) => RISK_CONTROL_FIELDS.find((item) => item.path === path)!;
  const sector = field("constraint_enforcement.sector_limit_pct");
  const crash = field("execution.protective_sells_on_crash_days");
  const drift = field("execution.protective_sells_skip_drift_guard");
  const live = {
    constraint_enforcement: { sector_limit_pct: "disabled", top3_limit_pct: "disabled" },
    enhanced_trading: { layer3: { sector_limit_pct: 40, top3_limit_pct: 45 } },
    execution: { allow_closed_market: true },
  };

  it("reads off on a desk that has never set them", () => {
    RISK_CONTROL_FIELDS.filter((item) => item.kind === "switch").forEach((item) => {
      expect(switchValue(live, item)).toBe(false);
      expect(switchValue({}, item)).toBe(false);
    });
  });

  it("reads on only for the exact stored on-value", () => {
    expect(switchValue({ constraint_enforcement: { sector_limit_pct: "hard" } }, sector)).toBe(true);
    expect(switchValue({ constraint_enforcement: { sector_limit_pct: "advisory" } }, sector)).toBe(false);
    expect(switchValue({ execution: { protective_sells_on_crash_days: true } }, crash)).toBe(true);
    expect(switchValue({ execution: { protective_sells_on_crash_days: "true" } }, crash)).toBe(false);
  });

  it("is no edit until flipped, and flipping writes only its own key", () => {
    expect(settingsChanges(live, {}, RISK_CONTROL_FIELDS)).toEqual([]);
    const changes = settingsChanges(live, {
      "constraint_enforcement.sector_limit_pct": "true",
      "execution.protective_sells_on_crash_days": "true",
      "execution.protective_sells_skip_drift_guard": "false",
    }, RISK_CONTROL_FIELDS);
    expect(changes.map((item) => item.field.path)).toEqual([
      "constraint_enforcement.sector_limit_pct",
      "execution.protective_sells_on_crash_days",
    ]);
    expect(changesToSave(changes)).toEqual({
      constraint_enforcement: { sector_limit_pct: "hard" },
      execution: { protective_sells_on_crash_days: true },
    });
  });

  it("turning a switch back off stores the off value", () => {
    const on = {
      constraint_enforcement: { sector_limit_pct: "hard" },
      execution: { protective_sells_skip_drift_guard: true },
    };
    const changes = settingsChanges(on, {
      "constraint_enforcement.sector_limit_pct": "false",
      "execution.protective_sells_skip_drift_guard": "false",
    }, [sector, drift]);
    expect(changesToSave(changes)).toEqual({
      constraint_enforcement: { sector_limit_pct: "disabled" },
      execution: { protective_sells_skip_drift_guard: false },
    });
  });

  it("edits a limit value within 1-100", () => {
    const changes = settingsChanges(live, { "enhanced_trading.layer3.top3_limit_pct": "60" }, RISK_CONTROL_FIELDS);
    expect(changesToSave(changes)).toEqual({ enhanced_trading: { layer3: { top3_limit_pct: 60 } } });
    const bad = settingsChanges(live, { "enhanced_trading.layer3.sector_limit_pct": "0" }, RISK_CONTROL_FIELDS);
    expect(bad[0].error).toBe("Minimum 1.");
  });
});

describe("regime view and stop switches", () => {
  const field = (path: string) => GROUPS.flatMap((g) => g.fields).find((item) => item.path === path)!;
  const view = field("regime.pm_view");
  const stop = field("regime.stop_mode");

  it("reads On for a desk that never set them, Off only for the old setting", () => {
    expect(switchValue({}, view)).toBe(true);
    expect(switchValue({}, stop)).toBe(true);
    expect(switchValue({ regime: { pm_view: "trend_weather", stop_mode: "flat" } }, view)).toBe(true);
    expect(switchValue({ regime: { pm_view: "classic" } }, view)).toBe(false);
    expect(switchValue({ regime: { stop_mode: "by_label" } }, stop)).toBe(false);
  });

  it("is no edit until flipped, and each value is stored as the server expects", () => {
    expect(settingsChanges({}, {}, [view, stop])).toEqual([]);
    const off = settingsChanges({}, { "regime.pm_view": "false", "regime.stop_mode": "false" }, [view, stop]);
    expect(changesToSave(off)).toEqual({ regime: { pm_view: "classic", stop_mode: "by_label" } });
    const on = settingsChanges(
      { regime: { pm_view: "classic", stop_mode: "by_label" } },
      { "regime.pm_view": "true", "regime.stop_mode": "true" },
      [view, stop],
    );
    expect(changesToSave(on)).toEqual({ regime: { pm_view: "trend_weather", stop_mode: "flat" } });
  });

  it("sits with the Market Regime switch, under Title Case labels", () => {
    const paths = GROUPS.flatMap((g) => g.fields).map((f) => f.path);
    const at = paths.indexOf("regime.enabled");
    expect(paths.slice(at, at + 3)).toEqual(["regime.enabled", "regime.pm_view", "regime.stop_mode"]);
    expect([view.label, stop.label]).toEqual(["Trend And Risk Weather", "Flat Regime Stop"]);
  });
});

describe("PM brief switches", () => {
  const brief = GROUPS.find((group) => group.id === "brief")!.fields;
  const priceFacts = brief.find((field) => field.path === "price_facts_prompt")!;
  const tail = brief.find((field) => field.path === "candidate_tail_prompt")!;

  it("reads off on a desk that has never set them, on only for true", () => {
    expect(brief.map((field) => field.path)).toEqual([
      "price_facts_prompt", "candidate_tail_prompt", "factor_efficacy_prompt",
    ]);
    expect(switchValue({}, priceFacts)).toBe(false);
    expect(switchValue({}, tail)).toBe(false);
    expect(switchValue({ price_facts_prompt: true }, priceFacts)).toBe(true);
    expect(switchValue({ candidate_tail_prompt: false }, tail)).toBe(false);
  });

  it("flipping one writes only its own boolean", () => {
    const changes = settingsChanges({}, { candidate_tail_prompt: "true" }, brief);
    expect(changesToSave(changes)).toEqual({ candidate_tail_prompt: true });
    const off = settingsChanges({ price_facts_prompt: true }, { price_facts_prompt: "false" }, brief);
    expect(changesToSave(off)).toEqual({ price_facts_prompt: false });
  });

  it("saves without a rescan only when every key is prompt-only", () => {
    expect(savesWithRescan({ price_facts_prompt: true, candidate_tail_prompt: true })).toBe(false);
    expect(savesWithRescan({ price_facts_prompt: true, max_position_pct: 12 })).toBe(true);
    expect(savesWithRescan({ universe: { filters: { min_price: 1 } } })).toBe(true);
    expect(savesWithRescan({})).toBe(false);
    expect([...PROMPT_ONLY_KEYS].sort()).toEqual([
      "ai_effort", "ai_model", "ai_provider", "audience_facts_prompt", "candidate_tail_prompt",
      "candidate_tail_size", "factor_efficacy_prompt", "journal_ai_model", "journal_ai_provider",
      "price_facts_prompt", "social_heat_prompt",
    ]);
  });
});

describe("Factor track record switch", () => {
  const field = GROUPS.find((group) => group.id === "brief")!.fields
    .find((f) => f.path === "factor_efficacy_prompt")!;

  it("reads off on a desk that has never set it, on only for true", () => {
    expect(field.kind).toBe("switch");
    expect(switchValue({}, field)).toBe(false);
    expect(switchValue({ factor_efficacy_prompt: false }, field)).toBe(false);
    expect(switchValue({ factor_efficacy_prompt: true }, field)).toBe(true);
  });

  it("writes only its own boolean and saves without a rescan", () => {
    const on = settingsChanges({}, { factor_efficacy_prompt: "true" }, [field]);
    expect(changesToSave(on)).toEqual({ factor_efficacy_prompt: true });
    expect(savesWithRescan(changesToSave(on))).toBe(false);
  });

  it("greys with a note while Memory is off, and not otherwise", () => {
    expect(inactiveNote({ memory_enabled: false }, {}, field)).toBe("Only used when Memory is on");
    expect(inactiveNote({}, {}, field)).toBeNull();
    expect(inactiveNote({ memory_enabled: false }, { memory_enabled: "true" }, field)).toBeNull();
  });
});

describe("Mandate gate switch", () => {
  const field = GROUPS.flatMap((g) => g.fields).find((f) => f.path === "mandate_gate.mode") as FieldDef;

  it("sits in the mandate group after the Strategy DNA", () => {
    const group = GROUPS.find((g) => g.id === "mandate")!;
    expect(group.fields.map((f) => f.path)).toEqual(["strategy_dna", "mandate_gate.mode"]);
    expect(field.label).toBe("Mandate gate");
    expect(field.kind).toBe("switch");
  });

  it("reads only enforce as on; shadow, off and a missing block are off", () => {
    expect(switchValue({ mandate_gate: { mode: "enforce" } }, field)).toBe(true);
    expect(switchValue({ mandate_gate: { mode: "shadow" } }, field)).toBe(false);
    expect(switchValue({ mandate_gate: { mode: "off" } }, field)).toBe(false);
    expect(switchValue({}, field)).toBe(false);
  });

  it("turning it on writes enforce, and off writes off, with a rescan", () => {
    const on = settingsChanges({ mandate_gate: { mode: "off" } }, { "mandate_gate.mode": "true" }, [field]);
    expect(changesToSave(on)).toEqual({ mandate_gate: { mode: "enforce" } });
    const off = settingsChanges({ mandate_gate: { mode: "enforce" } }, { "mandate_gate.mode": "false" }, [field]);
    expect(changesToSave(off)).toEqual({ mandate_gate: { mode: "off" } });
    expect(savesWithRescan(changesToSave(on))).toBe(true);
  });

  it("explains cost and the daily cap in the detail", () => {
    expect(field.detail).toContain("about $2 per 1,000");
    expect(field.detail).toContain("up to $5 a day");
  });
});

describe("settings that only work while Market Regime is on", () => {
  const find = (path: string) => GROUPS.flatMap((g) => g.fields).find((f) => f.path === path)!;

  it("marks exactly the two regime sub-settings, and nothing else, as regime-only", () => {
    const dependent = GROUPS.flatMap((g) => g.fields).filter((f) => f.onlyWhenOn?.path === "regime.enabled");
    expect(dependent.map((f) => f.path).sort()).toEqual(["regime.pm_view", "regime.stop_mode"]);
  });

  it("shows the note only while Market Regime is off, following unsaved edits first", () => {
    const pmView = find("regime.pm_view");
    const note = "Only used when Market Regime is on";
    expect(inactiveNote({ regime: { enabled: false } }, {}, pmView)).toBe(note);
    expect(inactiveNote({ regime: { enabled: true } }, {}, pmView)).toBeNull();
    expect(inactiveNote({}, {}, pmView)).toBeNull(); // regime is on by default
    // Toggling Market Regime in the form updates the note before saving.
    expect(inactiveNote({ regime: { enabled: true } }, { "regime.enabled": "false" }, pmView)).toBe(note);
    expect(inactiveNote({ regime: { enabled: false } }, { "regime.enabled": "true" }, find("regime.stop_mode"))).toBeNull();
  });

  it("does not grey Market Regime itself or an unrelated setting, and does not lock the switch", () => {
    const off = { regime: { enabled: false } };
    expect(inactiveNote(off, {}, find("regime.enabled"))).toBeNull();
    expect(inactiveNote(off, {}, find("memory_enabled"))).toBeNull();
    // Still editable: an edit while regime is off is a normal change.
    const changes = settingsChanges({ regime: { enabled: false, pm_view: "trend_weather" } }, { "regime.pm_view": "false" }, [find("regime.pm_view")]);
    expect(changes).toHaveLength(1);
  });
});
