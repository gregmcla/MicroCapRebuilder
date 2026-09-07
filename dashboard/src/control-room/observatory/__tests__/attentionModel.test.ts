import { describe, expect, it } from "vitest";
import {
  freshNarrative,
  freshSuffix,
  narrativeBeats,
  textMentions,
} from "../attentionModel";

describe("PM mention receipts", () => {
  it("finds new text across appended, repeated and rolling provider windows", () => {
    expect(freshSuffix("Review NEM. ", "Review NEM. Compare AIZ.")).toBe(
      "Compare AIZ.",
    );
    expect(
      freshSuffix(
        "Review NEM. Compare AIZ.",
        "NEM. Compare AIZ. Return to NEM.",
      ),
    ).toBe(" Return to NEM.");
    expect(freshSuffix("NEM", "NEM")).toBe("");
    expect(freshSuffix("earlier window", "new window")).toBe("new window");
  });
  it("matches exact symbols and disambiguates common words", () => {
    expect(
      textMentions("NEM NEMESIS, BRK.B and $A; IT is ON. $IT and $ON.", [
        "NEM",
        "BRK.B",
        "A",
        "IT",
        "ON",
      ]),
    ).toEqual(["NEM", "BRK.B", "A", "IT", "ON"]);
  });
  it("preserves comparisons, returns and decimal prices in narrative order", () => {
    const beats = narrativeBeats(
      "NEM is at 42.50. Compare BRK.B with AIZ. Return to NEM.",
      ["NEM", "BRK.B", "AIZ"],
    );
    expect(beats.map((b) => b.tickers)).toEqual([
      ["NEM"],
      ["BRK.B", "AIZ"],
      ["NEM"],
    ]);
    expect(beats[0].text).toBe("NEM is at 42.50.");
  });
  it("defers unfinished ticker tokens and catches a split ticker once complete", () => {
    expect(freshNarrative("", "Consider NE", ["NE", "NEM"])).toEqual([]);
    expect(
      freshNarrative("Consider NE", "Consider NEM next. ", ["NE", "NEM"])[0]
        .tickers,
    ).toEqual(["NEM"]);
  });
  it("captures every new sentence in one receipt without relighting older sentences", () => {
    const prior = "Consider NEM. ";
    const next = `${prior}Compare AIZ and IEX. Return to NEM. `;
    expect(
      freshNarrative(prior, next, ["NEM", "AIZ", "IEX"]).map((b) => b.tickers),
    ).toEqual([["AIZ", "IEX"], ["NEM"]]);
    expect(
      freshNarrative(next, `${next}Further resear`, ["NEM", "AIZ", "IEX"]),
    ).toEqual([]);
  });
});
