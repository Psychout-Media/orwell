import { describe, it, expect } from "vitest";
import { GameSessionAdapter } from "../../src/adapters/engine/GameSessionAdapter";
import { PLAYER } from "../../src/domain/ids";
import type { EntityId } from "../../src/domain/ids";
import type { Room, Zone } from "../../src/domain/house";
import type { GameHouse } from "../../src/engine/characterFactory";

/**
 * ORW-1313 (TC-5.3): `recordHeldAssurance` writes the assurance a draft's recordInteraction carried, once the one check passed the reply. Same row as the recorded-scene path (from the
 * houseguest to the player, the engine's sincerity), heard by those in earshot (limited to the scene's named people when given), never by someone in another zone or room. Roles only.
 */
type Priv = { live: { assurances?: { items: Array<{ from: string; to: string; kind: string; heardBy?: string[]; sincerity: number }> }; champagneCircle?: string };
  presence: Map<EntityId, Room>; presenceZone: Map<EntityId, Zone> | null; assurancesEnabled: boolean; memoryPromisesEnabled: boolean };

function scene() {
  const g = new GameSessionAdapter();
  g.createCharacter({ playerName: "The Player", seed: 31 });
  g.noteMessage({ messageId: "m-1313-1" });
  const p = g as unknown as Priv;
  p.live.champagneCircle = undefined;
  p.assurancesEnabled = true;
  p.memoryPromisesEnabled = true;
  const [giver, near, far, elsewhere] = (g as unknown as { house: GameHouse }).house.npcs.map((n) => n.id) as [EntityId, EntityId, EntityId, EntityId];
  p.presence = new Map<EntityId, Room>([[PLAYER, "backyard"], [giver, "backyard"], [near, "backyard"], [far, "backyard"], [elsewhere, "kitchen"]]);
  p.presenceZone = new Map<EntityId, Zone>([[PLAYER, "poolside"], [giver, "poolside"], [near, "poolside"], [far, "workout"]]);
  return { g, p, giver, near, far, elsewhere };
}
const rows = (p: Priv) => p.live.assurances?.items ?? [];

describe("ORW-1313: the held assurance is written once the reply passed", () => {
  it("writes one row from the houseguest to the player, heard by those in earshot only", () => {
    const { g, p, giver, near, far, elsewhere } = scene();
    const before = rows(p).length;
    expect(g.recordHeldAssurance({ from: giver, kind: "vote" })).toEqual({ accepted: true });
    const r = rows(p).slice(before);
    expect(r).toHaveLength(1);
    expect(r[0]).toMatchObject({ from: giver, to: PLAYER, kind: "vote" });
    expect(r[0]!.heardBy).toEqual([near]);
    expect(r[0]!.heardBy).not.toContain(far);
    expect(r[0]!.heardBy).not.toContain(elsewhere);
  });

  it("never writes the same houseguest's same open assurance twice in a week (review)", () => {
    const { g, p, giver } = scene();
    const before = rows(p).length;
    expect(g.recordHeldAssurance({ from: giver, kind: "safe" })).toEqual({ accepted: true });
    expect(g.recordHeldAssurance({ from: giver, kind: "safe" })).toEqual({ accepted: false, reason: "already-held" });
    expect(rows(p).length - before).toBe(1);
    expect(g.recordHeldAssurance({ from: giver, kind: "vote" })).toEqual({ accepted: true });
  });

  it("limits who heard it to the scene's named people when given", () => {
    const { g, p, giver } = scene();
    const before = rows(p).length;
    expect(g.recordHeldAssurance({ from: giver, kind: "loyal", withIds: [giver] })).toEqual({ accepted: true });
    expect(rows(p).slice(before)[0]!.heardBy).toBeUndefined();
  });

  it("refuses a giver out of earshot, the player, an unknown id or a bad kind, and writes nothing", () => {
    const { g, p, far, elsewhere } = scene();
    const before = rows(p).length;
    expect(g.recordHeldAssurance({ from: far, kind: "vote" })).toEqual({ accepted: false, reason: "not-here" });
    expect(g.recordHeldAssurance({ from: elsewhere, kind: "vote" })).toEqual({ accepted: false, reason: "not-here" });
    expect(g.recordHeldAssurance({ from: PLAYER, kind: "vote" })).toEqual({ accepted: false, reason: "bad-shape" });
    expect(g.recordHeldAssurance({ from: "npc:nobody", kind: "vote" })).toEqual({ accepted: false, reason: "bad-shape" });
    expect(g.recordHeldAssurance({ from: elsewhere, kind: "forever" as "vote" })).toEqual({ accepted: false, reason: "bad-shape" });
    expect(rows(p)).toHaveLength(before);
  });

  it("is off when assurances are off", () => {
    const { g, p, giver } = scene();
    p.assurancesEnabled = false;
    expect(g.recordHeldAssurance({ from: giver, kind: "vote" })).toEqual({ accepted: false, reason: "off" });
  });
});
