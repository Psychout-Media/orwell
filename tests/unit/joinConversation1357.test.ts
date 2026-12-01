import { describe, it, expect } from "vitest";
import { GameSessionAdapter } from "../../src/adapters/engine/GameSessionAdapter";
import { PLAYER } from "../../src/domain/ids";
import type { EntityId } from "../../src/domain/ids";
import type { Room, Zone } from "../../src/domain/house";
import type { GameHouse } from "../../src/engine/characterFactory";
import { decideZoneJoin, type ZoneJoinInput } from "../../src/engine/zoneJoin";

/**
 * ORW-1357 (version 2, rules A to E, F, H): `joinConversation` makes the player's zone follow what the player DID. Roles only (H1..H5 are the engine's own seated houseguests).
 */
const ZONES = ["poolside", "patio", "workout"];
const base = (over: Partial<ZoneJoinInput>): ZoneJoinInput => ({ playerZone: "poolside", occupants: [], zones: ZONES, ...over });
const oc = (id: string, zone: string, asleep = false) => ({ id, zone, ...(asleep ? { asleep } : {}) });

describe("ORW-1357 the decision (pure)", () => {
  it("A: the player says they go over to X: the player moves to X's zone, even with an awake houseguest at their end", () => {
    const d = decideZoneJoin(base({ occupants: [oc("jo", "poolside"), oc("x", "workout")], approach: "x" }), "me");
    expect(d).toMatchObject({ moved: "player", zone: "workout", who: "x" });
    expect(d.seats).toEqual([{ id: "me", zone: "workout" }]);
  });
  it("A: refused when X is asleep or in a locked private talk, nothing moves", () => {
    expect(decideZoneJoin(base({ occupants: [oc("x", "workout", true)], approach: "x" }), "me")).toMatchObject({ moved: "none", refused: "asleep", who: "x", seats: [] });
    expect(decideZoneJoin(base({ occupants: [oc("x", "workout"), oc("jo", "poolside")], approach: "x", privateWith: "jo" }), "me")).toMatchObject({ moved: "none", refused: "private-talk", seats: [] });
  });
  it("B: with an awake houseguest at the player's end, a called or addressed X comes (the review's H1 case: the player stays with Jo)", () => {
    const occ = [oc("jo", "poolside"), oc("wren", "workout"), oc("kai", "workout")];
    const d = decideZoneJoin(base({ occupants: occ, callOver: ["wren"] }), "me");
    expect(d).toMatchObject({ moved: "houseguest", who: "wren", zone: "poolside" });
    expect(d.seats).toEqual([{ id: "wren", zone: "poolside" }]);
    expect(decideZoneJoin(base({ occupants: occ, addressed: "wren" }), "me").moved).toBe("houseguest");
  });
  it("B: nobody with the player and X in a group: the player joins X's zone; both alone: X comes", () => {
    expect(decideZoneJoin(base({ occupants: [oc("x", "patio"), oc("y", "patio")], addressed: "x" }), "me")).toMatchObject({ moved: "player", zone: "patio", who: "x" });
    expect(decideZoneJoin(base({ occupants: [oc("x", "patio")], addressed: "x" }), "me")).toMatchObject({ moved: "houseguest", zone: "poolside", who: "x" });
    // a sleeper beside X does not make a group
    expect(decideZoneJoin(base({ occupants: [oc("x", "patio"), oc("z", "patio", true)], addressed: "x" }), "me").moved).toBe("houseguest");
  });
  it("B: an asleep or locked X moves nothing; X already with the player moves nothing", () => {
    expect(decideZoneJoin(base({ occupants: [oc("x", "patio", true)], addressed: "x" }), "me")).toMatchObject({ moved: "none", refused: "asleep" });
    expect(decideZoneJoin(base({ occupants: [oc("x", "patio"), oc("jo", "poolside")], callOver: ["x"], privateWith: "jo" }), "me")).toMatchObject({ moved: "none", refused: "private-talk" });
    expect(decideZoneJoin(base({ occupants: [oc("x", "poolside"), oc("y", "workout")], addressed: "x" }), "me").moved).toBe("none");
  });
  it("B: with several named, the first named decides; the address is evaluated first and a call-over applies to its own object (the review's second-pass case)", () => {
    const occ = [oc("jo", "poolside"), oc("a", "workout"), oc("b", "patio")];
    expect(decideZoneJoin(base({ occupants: occ, callOver: ["a", "b"] }), "me").who).toBe("a");
    expect(decideZoneJoin(base({ occupants: occ, callOver: ["b", "a"] }), "me").who).toBe("b");
    expect(decideZoneJoin(base({ occupants: occ, addressed: "b", callOver: ["a"] }), "me").who).toBe("b");
    // addressed Jo (already with the player) and a call-over aimed at someone else: the call-over still applies to its own object
    expect(decideZoneJoin(base({ occupants: occ, addressed: "jo", callOver: ["a"] }), "me").who).toBe("a");
    // the address alone, with the addressed person already here: nobody moves
    expect(decideZoneJoin(base({ occupants: occ, addressed: "jo" }), "me").moved).toBe("none");
  });
  it("how the player moved: a group, one person, or by rule D (drift)", () => {
    expect(decideZoneJoin(base({ occupants: [oc("x", "patio"), oc("y", "patio")], addressed: "x" }), "me").how).toBe("group");
    expect(decideZoneJoin(base({ occupants: [oc("jo", "poolside"), oc("x", "patio")], approach: "x" }), "me").how).toBe("one");
    expect(decideZoneJoin(base({ occupants: [oc("x", "patio")] }), "me").how).toBe("drift");
  });
  it("C: nothing done (a name merely mentioned) and an awake houseguest at the player's end: nobody moves", () => {
    expect(decideZoneJoin(base({ occupants: [oc("jo", "poolside"), oc("w", "workout"), oc("k", "workout")] }), "me")).toMatchObject({ moved: "none", seats: [] });
  });
  it("D: nobody at the player's end: join the last partners' zone (awake), else the fullest zone of awake houseguests", () => {
    const occ = [oc("p", "workout"), oc("a", "patio"), oc("b", "patio"), oc("c", "patio")];
    expect(decideZoneJoin(base({ occupants: occ, lastPartners: ["p"] }), "me")).toMatchObject({ moved: "player", zone: "workout" });
    expect(decideZoneJoin(base({ occupants: occ }), "me")).toMatchObject({ moved: "player", zone: "patio" });
  });
  it("D: never follows an asleep partner, and a sleeping crowd is not the fullest zone", () => {
    const occ = [oc("p", "workout", true), oc("a", "patio"), oc("s1", "workout", true), oc("s2", "workout", true)];
    expect(decideZoneJoin(base({ occupants: occ, lastPartners: ["p"] }), "me")).toMatchObject({ moved: "player", zone: "patio" });
    expect(decideZoneJoin(base({ occupants: [oc("p", "workout", true)], lastPartners: ["p"] }), "me").moved).toBe("none");
  });
  it("an asleep houseguest alone at the player's end does not count as someone with them", () => {
    expect(decideZoneJoin(base({ occupants: [oc("z", "poolside", true), oc("a", "patio")] }), "me")).toMatchObject({ moved: "player", zone: "patio" });
  });
});

type Priv = { presence: Map<EntityId, Room>; presenceZone: Map<EntityId, Zone> | null; live: { talkHold?: unknown; playedGame?: boolean; champagneCircle?: string }; convoPartners: { ids: EntityId[]; tick: number } | null; beatSeq: number };
function yard(zones: Record<string, Zone>, n = 5): { s: GameSessionAdapter; h: EntityId[]; p: Priv; names: string[] } {
  const s = new GameSessionAdapter();
  s.createCharacter({ playerName: "The Player", seed: 31 });
  const house = (s as unknown as { house: GameHouse }).house;
  const h = house.npcs.slice(0, n).map((x) => x.id);
  const p = s as unknown as Priv;
  p.live.champagneCircle = undefined;
  p.presence = new Map<EntityId, Room>([[PLAYER, "backyard"], ...h.map((id) => [id, "backyard"] as [EntityId, Room])]);
  p.presenceZone = new Map<EntityId, Zone>(Object.entries(zones).map(([k, z]) => [(k === "P" ? PLAYER : h[Number(k.slice(1)) - 1]!) as EntityId, z]));
  const wa = s.whereabouts()!;
  return { s, h, p, names: h.map((id) => wa.present.find((x) => x.id === id)!.name) };
}

describe("ORW-1357 joinConversation on the engine", () => {
  it("B: a called lone houseguest comes to a player who has company; the player does not leave the person in front of them", () => {
    const { s, h, p } = yard({ P: "poolside", H1: "poolside", H2: "workout", H3: "workout" });
    const r = s.joinConversation({ messageId: "m1", callOver: [h[1]!] });
    expect(r).toMatchObject({ moved: "houseguest", zone: "poolside", who: h[1] });
    expect(p.presenceZone!.get(h[1]!)).toBe("poolside");
    expect(p.presenceZone!.get(PLAYER)).toBe("poolside");
  });

  it("A: the engine's own parser reads 'walk over to <name>' and the player moves to that zone", () => {
    const { s, h, p, names } = yard({ P: "poolside", H1: "poolside", H2: "workout", H3: "workout" });
    const first = names[1]!.split(" ")[0]!;
    const r = s.joinConversation({ messageId: "m2", text: `I walk over to ${first}` });
    expect(r).toMatchObject({ moved: "player", zone: "workout", who: h[1] });
    expect(p.presenceZone!.get(PLAYER)).toBe("workout");
  });

  it("A: the forms the shared parser does not read (\"I go sit with X\", \"join X\", \"sit with X\") move the player; a question does not", () => {
    for (const [t, moves] of [["I go sit with %", true], ["join %", true], ["I sit with %.", true], ["should I go sit with %?", false], ["go to %", true], ["I walk over to %", true]] as Array<[string, boolean]>) {
      const { s, p, names } = yard({ P: "poolside", H1: "poolside", H2: "workout", H3: "workout" });
      const r = s.joinConversation({ messageId: "z", text: t.replace("%", names[1]!.split(" ")[0]!) });
      expect(r.moved, t).toBe(moves ? "player" : "none");
      expect(p.presenceZone!.get(PLAYER)).toBe(moves ? "workout" : "poolside");
    }
  });

  it("A refused: an approach to a houseguest in a locked private talk with someone else moves nothing", () => {
    const { s, h, p, names } = yard({ P: "poolside", H1: "poolside", H2: "workout" });
    p.live.playedGame = true;
    p.live.talkHold = { npc: h[0]!, room: "backyard", until: 1e9, private: true };
    const r = s.joinConversation({ messageId: "m3", text: `go to ${names[1]!.split(" ")[0]}` });
    expect(r).toMatchObject({ moved: "none", zone: "poolside", refused: "private-talk" });
    expect(p.presenceZone!.get(PLAYER)).toBe("poolside");
  });

  it("D: no one at the player's end: last partners' zone, else the fullest; a partner who left the room is ignored", () => {
    const a = yard({ P: "poolside", H1: "workout", H2: "patio", H3: "patio", H4: "patio", H5: "patio" });
    a.p.convoPartners = { ids: [a.h[0]!], tick: 0 };
    expect(a.s.joinConversation({ messageId: "m4" })).toMatchObject({ moved: "player", zone: "workout" });
    const b = yard({ P: "poolside", H1: "workout", H2: "patio", H3: "patio", H4: "patio", H5: "patio" });
    b.p.presence.set(b.h[0]!, "kitchen");
    b.p.convoPartners = { ids: [b.h[0]!], tick: 0 };
    expect(b.s.joinConversation({ messageId: "m5" }).zone).toBe("patio");
  });

  it("is idempotent per message id, never changes room, costs no beat and draws no seeded random", () => {
    const a = yard({ P: "poolside", H1: "poolside", H2: "workout", H3: "patio", H4: "patio", H5: "patio" });
    const b = yard({ P: "poolside", H1: "poolside", H2: "workout", H3: "patio", H4: "patio", H5: "patio" });
    const beat = a.p.beatSeq;
    const first = a.s.joinConversation({ messageId: "m8", callOver: [a.h[1]!] });
    a.p.presenceZone!.set(a.h[1]!, "workout");
    expect(a.s.joinConversation({ messageId: "m8", callOver: [a.h[1]!] })).toEqual(first);
    expect(a.p.presenceZone!.get(a.h[1]!)).toBe("workout");
    expect([...a.p.presence.values()].every((r) => r === "backyard")).toBe(true);
    expect(a.p.beatSeq).toBe(beat);
    a.p.presenceZone!.set(a.h[1]!, "poolside");
    a.s.noteMessage({ messageId: "n1" });
    b.s.joinConversation({ messageId: "x" });
    b.s.noteMessage({ messageId: "n1" });
    expect([...a.p.presence]).toEqual([...b.p.presence]);
  });

  it("a room without zones: nothing to join", () => {
    const { s, p } = yard({});
    for (const k of [...p.presence.keys()]) p.presence.set(k, "kitchen");
    expect(s.joinConversation({ messageId: "m9" })).toMatchObject({ moved: "none", zone: null });
  });

  it("E: while opted in, the player and the houseguests in conversation with them keep their zone through the tick that follows the announcement AND the ticks after the join; without the opt-in the same seeds drift", () => {
    let held = 0;
    let drifted = 0;
    for (const optIn of [true, false]) {
      for (let seed = 1; seed <= 8; seed++) {
        const { s, h, p } = yard({ P: "poolside", H1: "poolside", H2: "poolside", H3: "patio", H4: "patio", H5: "workout" });
        (p as unknown as { gameSeed: number }).gameSeed = seed;
        p.live.playedGame = true;
        const tether = (): void => (s as unknown as { tetherMark(ids: EntityId[]): void }).tetherMark([h[0]!, h[1]!]);
        const together = (): boolean => [PLAYER, h[0]!, h[1]!].every((id) => p.presenceZone!.get(id) === "poolside");
        const stay = (): boolean => [PLAYER, h[0]!, h[1]!].every((id) => p.presence.get(id) === "backyard");
        for (let i = 0; i < 8; i++) {
          s.noteMessage(optIn ? { messageId: `t${seed}-${i}`, zoneAware: true } : { messageId: `t${seed}-${i}` });
          tether();
          s.presenceTick(); // the tick the announcement steps: BEFORE the join
          if (!stay()) break;
          if (optIn) { expect(together(), "after the announcement tick, before the join").toBe(true); held++; } else if (!together()) drifted++;
          if (optIn) s.joinConversation({ messageId: `j${seed}-${i}` });
          s.presenceTick(); // a tick during the reply
          if (!stay()) break;
          if (optIn) { expect(together(), "after the join").toBe(true); held++; } else if (!together()) drifted++;
        }
      }
    }
    expect(held).toBeGreaterThan(20);
    expect(drifted).toBeGreaterThan(0);
  });
});
