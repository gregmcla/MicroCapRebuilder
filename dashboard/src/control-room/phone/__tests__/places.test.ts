import { describe, expect, it } from "vitest";
import { parseHash, to } from "../../router";
import { neighbourPath, placesOf, stripDesks } from "../places";

const places = placesOf([
  { id: "max", name: "MAX" },
  { id: "asymmetric-catalyst-hunters", name: "Asymmetric Catalyst" },
  { id: "stranger", name: "Stranger" },
]);

describe("placesOf", () => {
  it("puts Fleet first, then the roster in order", () => {
    expect(places.map((p) => p.id)).toEqual(["fleet", "max", "asymmetric-catalyst-hunters", "stranger"]);
  });
});

describe("neighbourPath", () => {
  it("keeps the journal when swiping to the next desk", () => {
    expect(neighbourPath(parseHash(to.journal("max")), 1, places)).toBe(to.journal("asymmetric-catalyst-hunters"));
  });

  it("keeps the watchlist workspace", () => {
    expect(neighbourPath(parseHash(to.watchlist("stranger")), -1, places)).toBe(
      to.watchlist("asymmetric-catalyst-hunters"),
    );
  });

  it("keeps the intelligence section", () => {
    expect(neighbourPath(parseHash(to.intelligence("max", "learning")), 1, places)).toBe(
      to.intelligence("asymmetric-catalyst-hunters", "learning"),
    );
  });

  it("drops a task panel such as settings to the next desk's positions", () => {
    expect(neighbourPath(parseHash(to.settings("max")), 1, places)).toBe(to.desk("asymmetric-catalyst-hunters"));
  });

  it("goes from the first desk back to Fleet, and from Fleet to the first desk", () => {
    expect(neighbourPath(parseHash(to.desk("max")), -1, places)).toBe(to.fleet);
    expect(neighbourPath(parseHash(to.fleet), 1, places)).toBe(to.desk("max"));
  });

  it("stops at both ends", () => {
    expect(neighbourPath(parseHash(to.fleet), -1, places)).toBeNull();
    expect(neighbourPath(parseHash(to.desk("stranger")), 1, places)).toBeNull();
  });

  it("falls back to Fleet when the desk has left the roster", () => {
    expect(neighbourPath(parseHash(to.desk("retired-desk")), 1, places)).toBe(to.fleet);
  });

  it("does not swipe from places outside the strip", () => {
    expect(neighbourPath(parseHash(to.review("max")), 1, places)).toBeNull();
  });
});

describe("stripDesks", () => {
  it("keeps the overview's order and drops paused and retired desks, like Home", () => {
    const desks = stripDesks([
      { id: "max", name: "MAX", status: "active" },
      { id: "manualbuy", name: "Manual", status: "paused" },
      { id: "old", name: "Old", status: "retired" },
      { id: "new", name: "New" },
    ]);
    expect(desks.map((d) => d.id)).toEqual(["max", "new"]);
  });
});
