import { describe, it, expect } from "vitest";
import { publicTraits, sharedAnonymousTraits, traitCounts } from "../../src/engine/allianceNaming";

/** ORW-788: public material for the sealed naming prompt. Hidden events never count; a public moment only the members shared fails the floor like any rare trait. Roles only. */
describe("ORW-788 publicTraits", () => {
  const ev = (id: string, hidden: boolean, witnessSet: string[], content = "a pot boils over and the kitchen erupts") => ({ id, type: "house-event", hidden, witnessSet, content });
  it("reads the public week results, the usual room and public moments; never a hidden event", () => {
    const t = publicTraits({
      weekDigests: [{ hoh: "h", nominees: ["n1", "n2"], vetoHolder: "n1", vetoUsed: true, replacement: "r" }],
      usualRoom: new Map([["a", "the Garden Room"]]),
      events: [ev("trigger:erupt:1:1:x", false, ["p", "a", "b"]), ev("trigger:erupt:1:2:y", true, ["c", "d"], "a secret blow-up"), ev("season:9", false, ["p", "e"], "names a person")],
    });
    expect(t.get("h")).toContain("has held Head of Household");
    expect(t.get("n1")).toEqual(expect.arrayContaining(["has sat on the block", "has won the veto"]));
    expect(t.get("n1")).not.toContain("was pulled off the block by a veto");
    expect(t.get("n2")).toContain("was pulled off the block by a veto");
    expect(t.get("a")).toEqual(expect.arrayContaining(["usually found in: the Garden Room", "was in the room when: a pot boils over and the kitchen erupts"]));
    expect(t.has("c")).toBe(false); // the hidden moment gives nothing
    expect(t.has("e")).toBe(false); // a season beat (names people) is not a public-moment source
  });
  it("a public moment never carries its week or day (no timing tied to the group)", () => {
    const t = publicTraits({ events: [ev("trigger:erupt:1:1:x", false, ["a"], "Week 2, day 4: An argument over the dishes boils over")] });
    expect(t.get("a")).toEqual(["was in the room when: An argument over the dishes boils over"]);
    expect(publicTraits({ events: [ev("trigger:erupt:1:2:y", false, ["b"], "At 3 a.m. a door slams")] }).has("b")).toBe(false);
  });
  it("a public moment only the members shared is dropped by the k-anonymity floor; one the wider house shared passes", () => {
    const only = publicTraits({ events: [ev("trigger:erupt:1:1:x", false, ["m1", "m2"])] });
    const wide = publicTraits({ events: [ev("trigger:erupt:1:1:x", false, ["m1", "m2", "o1", "o2"])] });
    for (const [pub, expectKept] of [[only, false], [wide, true]] as const) {
      const table = new Map<string, string[]>(["m1", "m2", "o1", "o2", "o3"].map((id) => [id, pub.get(id) ?? []]));
      const kept = sharedAnonymousTraits(["m1", "m2"], table, traitCounts(table));
      expect(kept.some((x) => x.startsWith("was in the room when:"))).toBe(expectKept);
    }
  });
});
