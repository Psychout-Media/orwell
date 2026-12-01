import { describe, it, expect } from "vitest";
import { playUntil } from "./playedSeason";
import { sceneKindOf, sceneOnlookers, scenePeople } from "../../src/domain/event";
import { RELATIONSHIP_CONSTANTS } from "../../src/engine/relationshipConstants";
import { PLAYER } from "../../src/domain/ids";

/**
 * ORW-833 part 2 REAL PATH: a player scene with bystanders in the room keeps everyone who heard it in its witness set (TC-5.6 unchanged) and records who took part in
 * `sceneParties`; a bystander then reads the pair as an onlooker, exactly as an onlooker reads an NPC pair's scene from `houseLife.seenBy`. Nothing set by hand. Roles only.
 */
describe("a player scene's bystanders are its onlookers (played)", () => {
  it("a warm player scene watched by a bystander raises the bystander's read of the pair; who heard it is unchanged", async () => {
    const at = await playUntil(4, (s) => (s.sess.live?.week ?? 0) >= 2 && !s.sess.getGameState().pending, { user: "wf-833b", maxMessages: 900 });
    const sess = at.sess;
    const base = (RELATIONSHIP_CONSTANTS.baseline.trust + RELATIONSHIP_CONSTANTS.baseline.affinity) / 2;
    const events = sess.record.events() as Array<{ type: string; interactionKind?: string; witnessSet: string[]; sceneParties?: string[]; houseLife?: { seenBy?: string[] } }>;
    const warm = (x: { type: string; interactionKind?: string }) => ["bonding", "alliance", "showmance", "strategy", "gossip"].includes(sceneKindOf(x));
    const cold = (x: { type: string; interactionKind?: string }) => ["conflict", "betrayal"].includes(sceneKindOf(x));
    let checked = 0;
    for (const e of events) {
      if (!e.sceneParties || !warm(e) || e.sceneParties.length !== 2) continue;
      for (const id of e.sceneParties) expect(e.witnessSet, "every party heard it").toContain(id);
      const partner = e.sceneParties.find((x) => x !== PLAYER)!;
      for (const by of sceneOnlookers(e)) {
        if (!sess.livingIds().includes(by) || !sess.livingIds().includes(partner) || by === PLAYER) continue;
        const key = [PLAYER, partner].sort().join("|");
        const net = events.filter((x) => (scenePeople(x).includes(by) || sceneOnlookers(x).includes(by)) && scenePeople(x).filter((w) => w !== by).sort().join("|") === key)
          .reduce((m, x) => m + (warm(x) ? 1 : cold(x) ? -1 : 0), 0);
        if (net <= 0) continue;
        expect(sess.perceivedBond(by, PLAYER, partner), "a bystander's read of the player's pair").toBeGreaterThan(base);
        checked++;
      }
    }
    expect(checked, "the played season had warm player scenes watched by a bystander").toBeGreaterThan(0);
  }, 600_000);
  it("scenePeople / sceneOnlookers: an event without sceneParties reads exactly as before", () => {
    expect(scenePeople({ witnessSet: ["a", "b"] })).toEqual(["a", "b"]);
    expect(sceneOnlookers({ witnessSet: ["a", "b"], houseLife: { seenBy: ["c"] } })).toEqual(["c"]);
    expect(scenePeople({ witnessSet: ["p", "a", "c"], sceneParties: ["p", "a"] })).toEqual(["p", "a"]);
    expect(sceneOnlookers({ witnessSet: ["p", "a", "c"], sceneParties: ["p", "a"] })).toEqual(["c"]);
  });
});
