import { describe, it, expect } from "vitest";
import { markerRows } from "../support/whatFired/player";

/** ORW-1611: the what-fired report counts feud formation and where each subject came from. Counts only: no pair key, no subject text. Roles only. */
describe("ORW-1611: feud rows", () => {
  const live = {
    choreFeuds: {
      "role-a|role-b": { n: 2, seen: 1, subject: "a sore point about the dishes", fromHistory: true, clashId: "c1", startedWith: "the first sore point" },
      "role-c|role-d": { n: 1, seen: 0, subject: "a routine matter", clashId: "" },
      "role-e|role-f": { n: 3, seen: 2, subject: "another routine matter" },
    },
  };

  it("the four rows are counted, and the two sources add up to the formed count", () => {
    const rows = markerRows([], live);
    expect(rows).toMatchObject({ "feud-formed": 3, "feud-from-clash": 1, "feud-from-routine": 2, "feud-reaimed": 1 });
    expect(rows["feud-from-clash"]! + rows["feud-from-routine"]!).toBe(rows["feud-formed"]);
  });

  it("no row name or value carries a pair key or a subject", () => {
    const text = JSON.stringify(markerRows([], live));
    expect(text).not.toMatch(/role-|sore point|routine matter|dishes/);
  });

  it("absent when there are no feuds", () => {
    expect(markerRows([], {})).toEqual({});
    expect(markerRows([], { choreFeuds: {} })).toEqual({});
  });
});
