import { describe, it, expect } from "vitest";
import { sceneKindOf } from "../../src/domain/event";

/**
 * ORW-833 REAL PATH: the scripted talking player plays a season; a houseguest who sat in the room for the player's warm scene with someone (a full co-witness) reads
 * that pair through what they saw, exactly as they read an NPC pair's warm scene. Before, the player's scenes (filed as `conversation` + `interactionKind`) never counted,
 * so the player read as a floater to the whole house. Nothing set by hand. Roles only.
 */
describe("a player scene counts by its kind (ORW-833; the played check is playerSceneOnlookers833)", () => {
  it("sceneKindOf: a player scene counts by its kind; every other event by its type", () => {
    expect(sceneKindOf({ type: "conversation", interactionKind: "bonding" })).toBe("bonding");
    expect(sceneKindOf({ type: "conversation" })).toBe("conversation");
    expect(sceneKindOf({ type: "conflict" })).toBe("conflict");
  });
});
