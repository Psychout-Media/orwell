import { advancePremiere } from "../support/premiereAdvance";
import { describe, it, expect } from "vitest";
import { GameSessionAdapter } from "../../src/adapters/engine/GameSessionAdapter";
import { GameSessionRegistry } from "../../src/composition/registry";
import { resolvePending } from "../../features/support/answerPending";
import { freeBedIn } from "../../src/engine/bedClaims";
import { roomDisplayName, WALKABLE_ROOMS, type Room } from "../../src/domain/house";

/**
 * ORW-1169 (prod 11-28 05:31-05:46Z, as codes): the player took one houseguest aside and talked; an invite to come along moved the player alone, the belt moved the partner mid-talk, and other houseguests walked into the talk.
 * A one-to-one talk holds the PARTNER: an invite moves them along (they may decline, and the move says so); the talk shows in the whereabouts. ORW-1523: the room is not locked, others may walk in. Roles only.
 */
type Live = { playedGame?: boolean; beds?: { owner: Record<string, string>; claims: unknown[] }; talkHold?: { npc: string; room: string; private: boolean } };
const liveOf = (s: GameSessionAdapter) => (s as unknown as { live: Live }).live;
const step = (s: GameSessionAdapter) => { const v = advancePremiere(s); if (v.pending) resolvePending(v.pending, (req) => void s.submitDecision(req)); };
let n = 0;

/** A played game where the player stands in `here` alone with ONE houseguest `val`, every other houseguest elsewhere, and `dest` is a different room. */
function oneToOne(): { s: GameSessionAdapter; here: Room; val: string; valName: string; others: string[]; dest: Room } {
  for (let seed = 1; seed < 40; seed++) {
    const s = new GameSessionRegistry().sandboxFor(`orw1169-${n++}`).session as GameSessionAdapter;
    s.setPremiereEntrancesEnabled(true);
    s.setBedRushEnabled(false);
    s.createCharacter({ playerName: "P", seed });
    liveOf(s).playedGame = true;
    s.noteMessage({ messageId: "m1" });
    for (let i = 0; i < 80 && (s as unknown as { live: { premiereEntrance: { stage: string } } }).live.premiereEntrance.stage !== "done"; i++) step(s);
    for (let i = 0; i < 60 && s.whereabouts()?.houseEvent; i++) step(s);
    (s as unknown as { ensureBeds(): unknown }).ensureBeds();
    const w = s.whereabouts();
    if (!w || w.houseEvent || (w.present?.length ?? 0) < 1) continue;
    const occ = s.occupancy()! as unknown as Map<string, Room>;
    const here = w.room as Room;
    const val = w.present![0]!.id;
    const away = (WALKABLE_ROOMS as readonly Room[]).filter((r) => r !== here && r !== "hoh-room" && !r.startsWith("bedroom"));
    const others: string[] = [];
    for (const id of [...occ.keys()]) {
      if (id === "player" || id === val) continue;
      if (occ.get(id) === here) occ.set(id, away[others.length % away.length]!);
      others.push(id);
    }
    // ORW-1300 slice 2: no move is read from words; the player's move in these tests is a typed bed claim, so the destination is a bedroom with a free spot
    const bedroom = (["bedroom-a", "bedroom-b", "bedroom-c"] as Room[]).find((r) => r !== here && freeBedIn((liveOf(s).beds ?? { owner: {}, claims: [] }) as never, r, new Set(s.livingIds())) !== undefined);
    if (!bedroom) continue;
    return { s, here, val, valName: w.present![0]!.name, others, dest: bedroom };
  }
  throw new Error("no seed put the player in company");
}

describe("ORW-1169: a one-to-one talk holds the partner", () => {
  it("a recorded scene with one partner alone in the room holds them and the whereabouts say so", () => {
    const { s, val } = oneToOne();
    s.noteConversationPartners([val as never], "strategy");
    expect(liveOf(s).talkHold).toMatchObject({ npc: val, private: true });
    expect(s.whereabouts()!.privateTalk?.with.id).toBe(val);
  });
  it("the belt cannot walk the partner out mid-talk; another houseguest CAN walk in, and the whereabouts say who can hear (ORW-1523)", () => {
    const { s, val, others, here, dest } = oneToOne();
    s.noteConversationPartners([val as never], "strategy");
    expect(s.recordHouseguestMove(val as never, dest).status).toBe("illegal");
    expect(s.recordHouseguestMove(others[0] as never, here).status).toBe("moved");
    expect(s.occupancy()!.get(val as never)).toBe(here);
    expect(s.whereabouts()!.privateTalk?.others?.map((o) => o.id)).toEqual([others[0]]);
  });
  it("the movement tick keeps the partner in the room", () => {
    const { s, val, here } = oneToOne();
    s.noteConversationPartners([val as never], "strategy");
    for (let i = 0; i < 25; i++) s.presenceTick();
    expect(s.occupancy()!.get(val as never)).toBe(here);
  });
  it("two houseguests in the room begins no private talk", () => {
    const { s, val, others, here } = oneToOne();
    (s.occupancy()! as unknown as Map<string, Room>).set(others[0]!, here);
    s.noteConversationPartners([val as never], "strategy");
    expect(liveOf(s).talkHold).toBeUndefined();
    expect(s.whereabouts()!.privateTalk).toBeUndefined();
  });
});

describe("ORW-1194: a private talk ends when the partner has left the room", () => {
  it("whoever moved them, the player is not told they are still talking privately, and the partner is not pulled back", () => {
    const { s, val, here, dest } = oneToOne();
    s.noteConversationPartners([val as never], "strategy");
    expect(s.whereabouts()!.privateTalk).toBeDefined();
    (s.occupancy() as unknown as Map<string, Room>).set(val, dest);
    expect(s.whereabouts()!.privateTalk).toBeUndefined();
    step(s);
    expect(s.whereabouts()!.room).toBe(here);
    expect(s.whereabouts()!.privateTalk).toBeUndefined();
  });
});

describe("ORW-1169: a named invite takes the invited along, who may decline", () => {
  it("'want to come?' with a destination moves the partner with the player, and the talk goes with them", () => {
    const { s, val, valName, dest, here } = oneToOne();
    s.noteConversationPartners([val as never], "strategy");
    (s as unknown as { talkAloneConsent: () => boolean }).talkAloneConsent = () => true;
    const r = s.resolvePlayerMove({ text: `I go to the ${roomDisplayName(dest)}, want to come?`, bed: { kind: "claim", room: dest } });
    const pm = r.playerMove as { to?: string; came?: string[]; declined?: string[] };
    expect(pm?.to).toBe(dest);
    expect(pm.came).toEqual([valName]);
    expect(s.occupancy()!.get(val as never)).toBe(dest);
    expect(s.whereabouts()!.privateTalk?.with.id).toBe(val);
    expect(s.recordHouseguestMove(val as never, here).status).toBe("illegal"); // our conversation is not done: the belt cannot take her back
  });
  it("a partner who declines stays, and the move says who declined", () => {
    const { s, val, valName, dest, here } = oneToOne();
    s.noteConversationPartners([val as never], "strategy");
    (s as unknown as { talkAloneConsent: () => boolean }).talkAloneConsent = () => false;
    const r = s.resolvePlayerMove({ text: `I go to the ${roomDisplayName(dest)}, want to come?`, bed: { kind: "claim", room: dest } });
    const pm = r.playerMove as { to?: string; came?: string[]; declined?: string[] };
    expect(pm?.to).toBe(dest);
    expect(pm.declined).toEqual([valName]);
    expect(pm.came).toBeUndefined();
    expect(s.occupancy()!.get(val as never)).toBe(here);
    expect(s.whereabouts()!.privateTalk).toBeUndefined();
  });
  it("a plain move with no invite leaves the partner behind and the talk ends", () => {
    const { s, val, valName, dest } = oneToOne();
    s.noteConversationPartners([val as never], "strategy");
    const r = s.resolvePlayerMove({ text: `I head to the ${roomDisplayName(dest)}.`, bed: { kind: "claim", room: dest } });
    const pm = r.playerMove as { stayed?: string[]; came?: string[] };
    expect(pm.stayed).toEqual([valName]);
    expect(s.whereabouts()!.privateTalk).toBeUndefined();
  });
});

describe("ORW-1193: the player's own refusal of company is not read as an invitation", () => {
  const SOLO = [
    (d: string) => `Come on, that is not fair. I am going to the ${d} by myself.`,
    (d: string) => `I do not want you to come along. I go to the ${d} alone.`,
    (d: string) => `Nobody follow me, I walk to the ${d}.`,
    (d: string) => `Do you want to come? No, never mind. I head to the ${d} alone.`,
    (d: string) => `I would like to be alone, so I head to the ${d}. Do not come with me.`,
    (d: string) => `I need some air, so I go to the ${d} on my own.`,
  ];
  for (const [i, line] of SOLO.entries()) {
    it(`solo line ${i + 1} leaves the houseguest where they are`, () => {
      const { s, val, valName, dest, here } = oneToOne();
      (s as unknown as { talkAloneConsent: () => boolean }).talkAloneConsent = () => true;
      const r = s.resolvePlayerMove({ text: line(roomDisplayName(dest)), bed: { kind: "claim", room: dest } });
      const pm = r.playerMove as { to?: string; came?: string[]; stayed?: string[] };
      expect(pm?.to).toBe(dest);
      expect(pm.came).toBeUndefined();
      expect(pm.stayed).toEqual([valName]);
      expect(s.occupancy()!.get(val as never)).toBe(here);
    });
  }
  it("controls: 'let's go' and a real invite still take them along", () => {
    for (const line of [(d: string) => `Let's go to the ${d}.`, (d: string) => `Come with me, I head to the ${d}.`]) {
      const { s, val, valName, dest } = oneToOne();
      (s as unknown as { talkAloneConsent: () => boolean }).talkAloneConsent = () => true;
      const text = line(roomDisplayName(dest));
      const r = s.resolvePlayerMove({ text, bed: { kind: "claim", room: dest } });
      expect(r.playerMove, text).not.toBeNull();
      expect((r.playerMove as { came?: string[] }).came).toEqual([valName]);
      expect(s.occupancy()!.get(val as never)).toBe(dest);
    }
  });
});

describe("ORW-1194: the house tour respects a private talk (the partner stays; the room is not locked, ORW-1523)", () => {
  it("over the tour's steps the partner stays", () => {
    for (const seed of [2, 4]) {
      const s = new GameSessionRegistry().sandboxFor(`orw1194-${n++}`).session as GameSessionAdapter;
      s.setPremiereEntrancesEnabled(true);
      s.setBedRushEnabled(true);
      s.setHouseTourEnabled(true);
      s.createCharacter({ playerName: "P", seed });
      liveOf(s).playedGame = true;
      s.noteMessage({ messageId: "m0" });
      const pe = () => (s as unknown as { live: { premiereEntrance: { stage: string; arrived: number; playerPos: number } } }).live.premiereEntrance;
      for (let i = 0; i < 20 && pe().arrived <= pe().playerPos; i++) step(s);
      const room = s.whereabouts()!.room as Room;
      const occ = s.occupancy()! as unknown as Map<string, Room>;
      const val = [...occ.keys()].find((id) => id !== "player")!;
      occ.set(val, room);
      (s as unknown as { live: { talkHold?: unknown } }).live.talkHold = { npc: val, room, until: (s as unknown as { absHour(): number }).absHour() + 3, private: true };
      for (let i = 0; i < 12 && pe().stage === "entrances"; i++) {
        s.noteMessage({ messageId: `t${i}` });
        (s as unknown as { applyTourPlacement(): void }).applyTourPlacement();
        if (!liveOf(s).talkHold) break;
        const o = s.occupancy()!;
        expect(o.get(val as never), `seed ${seed} step ${i}: partner stays`).toBe(room);
      }
    }
  });
});
