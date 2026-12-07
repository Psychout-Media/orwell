import { advancePremiere } from "../support/premiereAdvance";
import { describe, it, expect } from "vitest";
import { GameSessionAdapter } from "../../src/adapters/engine/GameSessionAdapter";
import { GameSessionRegistry } from "../../src/composition/registry";
import { resolvePending } from "../../features/support/answerPending";
import { WALKABLE_ROOMS, isPrivateRoom, type Room } from "../../src/domain/house";

/**
 * ORW-1284 (TC-2.7), the played probe: ask a houseguest to talk alone (the game grants it), then keep playing through the real turn path (messages with and without the world-first opt-in, the movement tick, many
 * long hang-outs, the advance beat) and assert at EVERY turn that no third houseguest is in the player's room. The overheard-lines step is asserted against the real room the tick rolls from. Roles only.
 */
type Live = { playedGame?: boolean; talkHold?: { npc: string; room: string; private: boolean; until: number }; premiereEntrance: { stage: string } };
const liveOf = (s: GameSessionAdapter) => (s as unknown as { live: Live }).live;
const step = (s: GameSessionAdapter) => { const v = advancePremiere(s); if (v.pending) resolvePending(v.pending, (req) => void s.submitDecision(req)); };
let n = 0;

function granted(seedFrom: number): { s: GameSessionAdapter; partner: string; room: Room; seed: number } {
  for (let seed = seedFrom; seed < seedFrom + 60; seed++) {
    const s = new GameSessionRegistry().sandboxFor(`orw1284-${n++}`).session as GameSessionAdapter;
    s.setPremiereEntrancesEnabled(true);
    s.setBedRushEnabled(false);
    s.setHangOutEnabled(true);
    s.setPerConversationClockEnabled(true);
    s.createCharacter({ playerName: "P", seed });
    liveOf(s).playedGame = true;
    s.noteMessage({ messageId: "m0" });
    for (let i = 0; i < 80 && liveOf(s).premiereEntrance.stage !== "done"; i++) step(s);
    for (let i = 0; i < 60 && s.whereabouts()?.houseEvent; i++) step(s);
    const w = s.whereabouts();
    if (!w || w.houseEvent || (w.present?.length ?? 0) < 1) continue;
    const here = w.room as Room;
    if (isPrivateRoom(here)) continue;
    const partner = w.present![0]!.id;
    const occ = s.occupancy()! as unknown as Map<string, Room>;
    const away = (WALKABLE_ROOMS as readonly Room[]).filter((r) => r !== here && !isPrivateRoom(r));
    let k = 0;
    for (const id of [...occ.keys()]) if (id !== "player" && id !== partner && occ.get(id) === here) occ.set(id, away[k++ % away.length]!);
    const r = s.askToTalkAlone({ npcId: partner as never });
    if (r?.outcome !== "accepted") continue;
    return { s, partner, room: s.occupancy()!.get("player" as never) as Room, seed };
  }
  throw new Error("no seed granted a private talk");
}
const thirds = (s: GameSessionAdapter, partner: string): string[] => {
  const occ = s.occupancy()!;
  const room = occ.get("player" as never);
  return [...occ].filter(([id, r]) => id !== "player" && id !== partner && r === room).map(([id]) => String(id));
};

describe("ORW-1284 played: a granted private talk keeps everyone else out, turn after turn", () => {
  it("5 messages (plain and opted-in), ticks and a long hang-out each turn: nobody else appears", () => {
    for (const seed0 of [1, 70, 200]) {
      const { s, partner } = granted(seed0);
      const log: string[] = [];
      for (let i = 0; i < 40; i++) {
        s.noteMessage({ messageId: `t${i}`, ...(i % 2 === 0 ? { worldFirst: true } : {}) } as never);
        if (!liveOf(s).talkHold) break; // the talk ended on its own terms (the hold lapsed, the partner left): the lock is no longer owed
        for (let k = 0; k < 3; k++) s.presenceTick();
        if (i % 3 === 0) { const h = s.hangOut({ maxMinutes: 90 }); log.push(`hang:${h.stopReason}`); }
        else if (i % 3 === 1) step(s);
        if (!liveOf(s).talkHold) break;
        expect(thirds(s, partner), `seed0 ${seed0} turn ${i} (${log.join(",")}): a third houseguest is in the room of a granted private talk`).toEqual([]);
      }
    }
  });

  it("the ask-for-alone then 5 plain messages control: the hold stands and nobody joins", () => {
    const { s, partner } = granted(300);
    for (let i = 0; i < 5; i++) {
      s.noteMessage({ messageId: `c${i}` });
      s.presenceTick();
      expect(liveOf(s).talkHold, `message ${i}: the talk stands`).toMatchObject({ npc: partner, private: true });
      expect(thirds(s, partner), `message ${i}`).toEqual([]);
    }
  });

  it("the opt-in lock reads off the turn: a plain (non-opted) turn reports no locked room while the movement lock still holds", () => {
    const { s, partner } = granted(500);
    s.noteMessage({ messageId: "p1" });
    expect(s.privateTalkRoom(), "plain turn: the overhear step is not told the room").toBeUndefined();
    for (let i = 0; i < 30; i++) s.presenceTick();
    expect(thirds(s, partner)).toEqual([]);
    s.noteMessage({ messageId: "p2", worldFirst: true } as never);
    expect(s.privateTalkRoom(), "opted-in turn: the room is reported").toBe(liveOf(s).talkHold!.room);
  });
});
