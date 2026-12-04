import { describe, it, expect } from "vitest";
import { GameSessionAdapter } from "../../src/adapters/engine/GameSessionAdapter";
import { PLAYER } from "../../src/domain/ids";
import type { EntityId } from "../../src/domain/ids";
import type { Room, Zone } from "../../src/domain/house";
import type { GameHouse } from "../../src/engine/characterFactory";

/**
 * ORW-1316 (TC-5.6; ADR 0023 step 5, "with who heard them"): everything recorded about a scene lists exactly who was there to hear it. The scene record (`recordInteraction`) already drops a named
 * witness who is elsewhere or out of earshot (tests/unit/coPresenceReconcile.test.ts). The open ledger (promises, plans, offers, claims in narration) took `whereabouts().present`, which in a zoned
 * room still lists a houseguest seated in another zone (flagged `outOfEarshot`), so a far-zone houseguest was recorded as a hearer. Roles only; the cast comes from a seed.
 */
type Priv = { openLedger: { entries: Array<{ witnesses: string[]; speaker: string }> }; presence: Map<EntityId, Room>; presenceZone: Map<EntityId, Zone> | null; live?: { champagneCircle?: string } };

function seatedScene(): { g: GameSessionAdapter; near: EntityId; far: EntityId; elsewhere: EntityId } {
  const g = new GameSessionAdapter();
  g.createCharacter({ playerName: "The Player", seed: 31 });
  g.noteMessage({ messageId: "m-1316-1" });
  const house = (g as unknown as { house: GameHouse }).house;
  const p = g as unknown as Priv;
  p.live!.champagneCircle = undefined;
  const [near, far, elsewhere] = house.npcs.map((n) => n.id) as [EntityId, EntityId, EntityId];
  p.presence = new Map<EntityId, Room>([[PLAYER, "backyard"], [near, "backyard"], [far, "backyard"], [elsewhere, "kitchen"]]);
  p.presenceZone = new Map<EntityId, Zone>([[PLAYER, "poolside"], [near, "poolside"], [far, "workout"]]);
  return { g, near, far, elsewhere };
}
const promise = (speaker: string) => ({ text: "I promise I will not put you up this week", speaker, addressedTo: ["player"], kind: "promise" });

describe("the open ledger lists exactly who was there to hear it", () => {
  it("a promise recorded in a zoned room lists the houseguest in the player's zone and the player, never the far-zone one or the one in another room", () => {
    const { g, near, far, elsewhere } = seatedScene();
    expect(g.recordOpenLedger(promise(near))).toMatchObject({ accepted: true });
    const e = (g as unknown as Priv).openLedger.entries[0]!;
    expect([...e.witnesses].sort()).toEqual([near, "player"].sort());
    expect(e.witnesses).not.toContain(far);
    expect(e.witnesses).not.toContain(elsewhere);
  });

  it("the whereabouts read still lists the far-zone houseguest as present (flagged), so the rule is the ledger's, not a change to who is in the room", () => {
    const { g, far } = seatedScene();
    const by = new Map(g.whereabouts()!.present.map((x) => [x.id, x]));
    expect(by.get(far)?.outOfEarshot).toBe(true);
  });

  it("a promise voiced by someone out of earshot is not recorded as heard (the engine refuses it, not-present)", () => {
    const { g, far } = seatedScene();
    expect(g.recordOpenLedger(promise(far))).toMatchObject({ accepted: false });
    expect((g as unknown as Priv).openLedger.entries).toHaveLength(0);
  });

  it("an un-zoned room: everyone present hears, as before", () => {
    const { g, near, far } = seatedScene();
    const p = g as unknown as Priv;
    p.presence = new Map<EntityId, Room>([[PLAYER, "kitchen"], [near, "kitchen"], [far, "kitchen"]]);
    p.presenceZone = null;
    expect(g.recordOpenLedger(promise(near))).toMatchObject({ accepted: true });
    expect([...(p.openLedger.entries[0]!.witnesses)].sort()).toEqual([near, far, "player"].sort());
  });
});
