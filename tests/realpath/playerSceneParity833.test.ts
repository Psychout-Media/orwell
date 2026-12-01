import { describe, it, expect } from "vitest";
import { playUntil } from "./playedSeason";
import { sceneKindOf } from "../../src/domain/event";
import { RELATIONSHIP_CONSTANTS } from "../../src/engine/relationshipConstants";
import { PLAYER } from "../../src/domain/ids";

/**
 * ORW-833 REAL PATH: the scripted talking player plays a season; a houseguest who sat in the room for the player's warm scene with someone (a full co-witness) reads
 * that pair through what they saw, exactly as they read an NPC pair's warm scene. Before, the player's scenes (filed as `conversation` + `interactionKind`) never counted,
 * so the player read as a floater to the whole house. Nothing set by hand. Roles only.
 */
describe("onlookers see the player's scenes under the same rule as NPC pairs (played)", () => {
  it("a co-witnessed warm player scene raises the onlooker's read of that pair above the stranger baseline", async () => {
    const at = await playUntil(4, (s) => (s.sess.live?.week ?? 0) >= 2 && !s.sess.getGameState().pending, { user: "wf-833", maxMessages: 900 });
    const sess = at.sess;
    expect(sess.live.playedGame).toBe(true);
    const base = (RELATIONSHIP_CONSTANTS.baseline.trust + RELATIONSHIP_CONSTANTS.baseline.affinity) / 2;
    const warm = new Set(["bonding", "alliance", "showmance"]);
    let checked = 0;
    for (const e of sess.record.events() as Array<{ type: string; interactionKind?: string; witnessSet: string[] }>) {
      if (e.type !== "conversation" || !warm.has(sceneKindOf(e)) || e.witnessSet.length !== 3 || !e.witnessSet.includes(PLAYER)) continue;
      const [holder] = e.witnessSet.filter((x) => x !== PLAYER && sess.livingIds().includes(x));
      const partner = e.witnessSet.find((x) => x !== PLAYER && x !== holder);
      if (!holder || !partner || !sess.livingIds().includes(partner)) continue;
      // the onlooker's net view of the pair (every warm or cold scene they saw): only cold scenes could hold it at or below the baseline
      const net = (sess.record.events() as Array<{ type: string; interactionKind?: string; witnessSet: string[]; houseLife?: { seenBy?: string[] } }>)
        .filter((x) => (x.witnessSet.includes(holder) || (x.houseLife?.seenBy ?? []).includes(holder)) && x.witnessSet.filter((w) => w !== holder).sort().join("|") === [PLAYER, partner].sort().join("|"))
        .reduce((m, x) => m + (warm.has(sceneKindOf(x)) || ["strategy", "gossip"].includes(sceneKindOf(x)) ? 1 : ["conflict", "betrayal"].includes(sceneKindOf(x)) ? -1 : 0), 0);
      if (net <= 0) continue;
      expect(sess.perceivedBond(holder, PLAYER, partner), `onlooker read of the player's pair`).toBeGreaterThan(base);
      checked++;
    }
    expect(checked, "the played season had co-witnessed warm player scenes").toBeGreaterThan(0);
  }, 600_000);
  it("sceneKindOf: a player scene counts by its kind; every other event by its type", () => {
    expect(sceneKindOf({ type: "conversation", interactionKind: "bonding" })).toBe("bonding");
    expect(sceneKindOf({ type: "conversation" })).toBe("conversation");
    expect(sceneKindOf({ type: "conflict" })).toBe("conflict");
  });
});
