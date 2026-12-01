import { describe, it, expect } from "vitest";
import { GameSessionAdapter } from "../../src/adapters/engine/GameSessionAdapter";
import { PLAYER } from "../../src/domain/ids";
import type { EntityId } from "../../src/domain/ids";
import type { Room, Zone } from "../../src/domain/house";
import type { GameHouse } from "../../src/engine/characterFactory";
import { decideZoneJoin } from "../../src/engine/zoneJoin";

/**
 * ORW-1357 point 1 and 2: `joinConversation` makes the player's zone follow the player inside a zoned room. Roles only (H1..H5 are the engine's own seated houseguests).
 */
type Priv = { presence: Map<EntityId, Room>; presenceZone: Map<EntityId, Zone> | null; live?: { talkHold?: unknown; playedGame?: boolean }; convoPartners: { ids: EntityId[]; tick: number } | null };
function yard(zones: Record<string, Zone>, n = 5): { s: GameSessionAdapter; h: EntityId[]; p: Priv } {
  const s = new GameSessionAdapter();
  s.createCharacter({ playerName: "The Player", seed: 31 });
  const house = (s as unknown as { house: GameHouse }).house;
  const h = house.npcs.slice(0, n).map((x) => x.id);
  const p = s as unknown as Priv;
  p.presence = new Map<EntityId, Room>([[PLAYER, "backyard"], ...h.map((id) => [id, "backyard"] as [EntityId, Room])]);
  p.presenceZone = new Map<EntityId, Zone>(Object.entries(zones).map(([k, z]) => [(k === "P" ? PLAYER : h[Number(k.slice(1)) - 1]!) as EntityId, z]));
  return { s, h, p };
}

describe("ORW-1357 joinConversation", () => {
  it("a lone, free target the player named comes to the player's zone", () => {
    const { s, h, p } = yard({ P: "poolside", H1: "poolside", H2: "workout", H3: "patio", H4: "patio", H5: "patio" });
    const r = s.joinConversation({ messageId: "m1", targetIds: [h[1]!] });
    expect(r.moved).toBe("houseguest");
    expect(r.zone).toBe("poolside");
    expect(r.with).toContain(h[1]!);
    expect(p.presenceZone!.get(h[1]!)).toBe("poolside");
    expect(p.presenceZone!.get(PLAYER)).toBe("poolside");
  });

  it("a target standing in a group makes the player join that zone", () => {
    const { s, h, p } = yard({ P: "poolside", H1: "workout", H2: "patio", H3: "patio", H4: "patio", H5: "patio" });
    const r = s.joinConversation({ messageId: "m2", targetIds: [h[2]!] });
    expect(r.moved).toBe("player");
    expect(r.zone).toBe("patio");
    expect(r.with.sort()).toEqual([h[1]!, h[2]!, h[3]!, h[4]!].sort());
    expect(p.presenceZone!.get(PLAYER)).toBe("patio");
    expect(p.presenceZone!.get(h[2]!)).toBe("patio");
  });

  it("a locked private talk with someone else moves nothing and says why", () => {
    const { s, h, p } = yard({ P: "poolside", H1: "poolside", H2: "workout", H3: "workout" });
    p.live!.playedGame = true;
    p.live!.talkHold = { npc: h[0]!, room: "backyard", until: 1e9, private: true };
    const r = s.joinConversation({ messageId: "m3", targetIds: [h[1]!] });
    expect(r).toMatchObject({ moved: "none", zone: "poolside", refused: "private-talk" });
    expect(p.presenceZone!.get(PLAYER)).toBe("poolside");
    expect(p.presenceZone!.get(h[1]!)).toBe("workout");
  });

  it("an asleep target moves nothing and says why", () => {
    const d = decideZoneJoin({ playerZone: "poolside", occupants: [{ id: "a", zone: "workout", asleep: true }, { id: "b", zone: "poolside" }], targetIds: ["a"], zones: ["poolside", "patio", "workout"] }, "player");
    expect(d).toMatchObject({ moved: "none", refused: "asleep", zone: "poolside", seats: [] });
  });

  it("no target, nobody in the player's zone: the player goes to the zone of their last partners, still in the room", () => {
    const { s, h, p } = yard({ P: "poolside", H1: "workout", H2: "patio", H3: "patio", H4: "patio", H5: "patio" });
    p.convoPartners = { ids: [h[0]!], tick: 0 };
    const r = s.joinConversation({ messageId: "m4" });
    expect(r.moved).toBe("player");
    expect(r.zone).toBe("workout");
    expect(p.presenceZone!.get(PLAYER)).toBe("workout");
  });

  it("no target, no partners: the player goes to the fullest zone", () => {
    const { s, p } = yard({ P: "poolside", H1: "workout", H2: "patio", H3: "patio", H4: "patio", H5: "workout" });
    const r = s.joinConversation({ messageId: "m5" });
    expect(r).toMatchObject({ moved: "player", zone: "patio" });
    expect(p.presenceZone!.get(PLAYER)).toBe("patio");
  });

  it("partners who left the room are ignored (fullest zone instead)", () => {
    const { s, h, p } = yard({ P: "poolside", H1: "workout", H2: "patio", H3: "patio", H4: "patio", H5: "patio" });
    p.presence.set(h[0]!, "kitchen");
    p.convoPartners = { ids: [h[0]!], tick: 0 };
    expect(s.joinConversation({ messageId: "m6" }).zone).toBe("patio");
  });

  it("with someone already in the player's zone nothing moves", () => {
    const { s, p } = yard({ P: "poolside", H1: "poolside", H2: "workout", H3: "workout" });
    const r = s.joinConversation({ messageId: "m7" });
    expect(r.moved).toBe("none");
    expect(p.presenceZone!.get(PLAYER)).toBe("poolside");
  });

  it("is idempotent per message id, never changes room, costs no beat and draws no seeded random", () => {
    const a = yard({ P: "poolside", H1: "workout", H2: "patio", H3: "patio", H4: "patio", H5: "patio" });
    const b = yard({ P: "poolside", H1: "workout", H2: "patio", H3: "patio", H4: "patio", H5: "patio" });
    const beat = (a.s as unknown as { beatSeq: number }).beatSeq;
    const first = a.s.joinConversation({ messageId: "m8", targetIds: [a.h[2]!] });
    a.p.presenceZone!.set(PLAYER, "poolside"); // something moved the player back (a drift); the repeat must not re-act
    const again = a.s.joinConversation({ messageId: "m8", targetIds: [a.h[2]!] });
    expect(again).toEqual(first);
    expect(a.p.presenceZone!.get(PLAYER)).toBe("poolside");
    expect([...a.p.presence.values()].every((r) => r === "backyard")).toBe(true);
    expect((a.s as unknown as { beatSeq: number }).beatSeq).toBe(beat);
    // Same seed, with and without the join: the next seeded steps are identical (the join consumed nothing).
    a.s.noteMessage({ messageId: "n1" });
    b.s.noteMessage({ messageId: "n1" });
    expect([...a.p.presence]).toEqual([...b.p.presence]);
  });

  it("a room without zones: nothing to join", () => {
    const { s, p } = yard({});
    for (const k of [...p.presence.keys()]) p.presence.set(k, "kitchen");
    expect(s.joinConversation({ messageId: "m9" })).toMatchObject({ moved: "none" });
  });
});
