import { describe, it, expect } from "vitest";
import { bedTable, claimBed, type BedsState } from "../../src/engine/beds";
import { swapBeds } from "../../src/engine/bedClaims";

/**
 * ORW-1157 acceptance, the two halves the trade tests do not pin: (1) an eviction frees the evicted houseguest's spot in the per-bed table, offered to a later sleeper who can take it;
 * (2) a swap the player asks for changes two owners in the engine and appends both claims (or, when the player has no spot, moves the owner to a free one). Roles only.
 */
describe("ORW-1157: an eviction frees a spot, and a later sleeper takes it", () => {
  it("the spot is free on the next night's table, offered in its room's free list, and claimable", () => {
    const state: BedsState = { owner: { a: "bedroom-a#s1", gone: "bedroom-a#s2", b: "bedroom-b#s1" }, claims: [] };
    const before = new Set(["a", "gone", "b"]);
    expect(bedTable(state, before, (r) => r, (w) => w).rooms[0]).toContain("single 2: gone");
    const after = new Set(["a", "b"]); // the evictee has left the house
    const t = bedTable(state, after, (r) => r, (w) => w);
    expect(t.rooms[0]).toContain("single 2: free");
    expect(t.freeByRoom["bedroom-a"]).toContain("single 2");
    expect(t.free).toBe(t.total - 2); // two spots held
    expect(claimBed(state, "b", "bedroom-a#s2", 4, "move", after)).toBe(true);
    expect(state.owner["b"]).toBe("bedroom-a#s2");
  });
});

describe("ORW-1157: a swap the player asks for changes two owners and records both", () => {
  const mk = (): { state: BedsState; inHouse: Set<string> } => ({ state: { owner: { player: "bedroom-a#s1", x: "bedroom-b#s1" }, claims: [] }, inHouse: new Set(["player", "x"]) });
  it("both own a spot: the two exchange, and two swap claims are appended", () => {
    const { state, inHouse } = mk();
    expect(swapBeds(state, "player", "x", undefined, 3, inHouse)).toBe(true);
    expect(state.owner["player"]).toBe("bedroom-b#s1");
    expect(state.owner["x"]).toBe("bedroom-a#s1");
    expect(state.claims.map((c) => c.why)).toEqual(["swap", "swap"]);
  });
  it("the owner holds nothing to give: nothing changes", () => {
    const { state, inHouse } = mk();
    delete state.owner["x"];
    expect(swapBeds(state, "player", "x", undefined, 3, inHouse)).toBe(false);
    expect(state.owner["player"]).toBe("bedroom-a#s1");
    expect(state.claims).toEqual([]);
  });
  it("the player holds no spot: the owner moves to the named free spot and the player takes theirs", () => {
    const { state, inHouse } = mk();
    delete state.owner["player"];
    expect(swapBeds(state, "player", "x", "bedroom-c#s1", 3, inHouse)).toBe(true);
    expect(state.owner["x"]).toBe("bedroom-c#s1");
    expect(state.owner["player"]).toBe("bedroom-b#s1");
  });
});
