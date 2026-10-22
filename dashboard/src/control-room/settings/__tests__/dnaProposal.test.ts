import { describe, expect, it } from "vitest";
import { derivationToSave, proposalPlan, type DnaProposal } from "../dnaProposal";

const proposal: DnaProposal = {
  refined_dna: "Sub-$300M inflections.",
  dna_sha256: "a".repeat(64),
  changes: [
    { path: "universe.filters.max_market_cap_m", label: "Maximum market cap ($M)", before: 900000000, after: 300, why: "under $300M" },
    { path: "max_positions", label: "Maximum positions", before: 12, after: 6, why: "4-6 positions" },
    { path: "max_position_pct", label: "Maximum position (%)", before: 20, after: 25, why: "sized to hurt" },
  ],
  derivation: { dna_sha256: "a".repeat(64), values: { "universe.filters.max_market_cap_m": 300 } },
};

describe("DNA proposal plan", () => {
  it("applies only accepted changes", () => {
    const plan = proposalPlan(proposal, new Set(["max_positions"]), new Set());
    expect(plan.apply.map((c) => c.path)).toEqual(["max_positions"]);
    expect(plan.overridden).toEqual([]);
  });

  it("never overwrites a field the owner edited by hand", () => {
    const plan = proposalPlan(
      proposal,
      new Set(["max_position_pct", "max_positions"]),
      new Set(["max_position_pct"]),
    );
    expect(plan.apply.map((c) => c.path)).toEqual(["max_positions"]);
    expect(plan.overridden.map((c) => c.path)).toEqual(["max_position_pct"]);
  });
});

describe("derivation stamp", () => {
  it("is saved for the exact DNA the proposal was made for", () => {
    expect(derivationToSave(proposal, "New DNA ", "New DNA")).toEqual(proposal.derivation);
  });

  it("is dropped when the DNA was edited after the proposal", () => {
    expect(derivationToSave(proposal, "New DNA", "New DNA, revised")).toBeNull();
    expect(derivationToSave(null, null, "x")).toBeNull();
    expect(derivationToSave(proposal, "x", undefined)).toBeNull();
  });
});
