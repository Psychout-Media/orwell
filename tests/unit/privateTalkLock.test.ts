import { describe, it, expect } from "vitest";
import { GameSessionRegistry } from "../../src/composition/registry";
import { composeRuntime } from "../../src/composition/runtime";
import { FakeClock } from "../../src/adapters/time/FakeClock";
import { HOUSE_ADJACENCY, type Room } from "../../src/domain/house";
import { rollOverhears } from "../../src/engine/presence";
import { SeededRandom } from "../../src/adapters/random/SeededRandom";
import { InMemoryEventStore } from "../../src/adapters/inmemory/InMemoryEventStore";
import { InMemoryKnowledgeService } from "../../src/adapters/inmemory/InMemoryKnowledgeService";
import { PLAYER, npc } from "../../src/domain/ids";
import type { EntityId } from "../../src/domain/ids";

/**
 * World first, slice S5 (ORW-1247 / TC-2.7): in a private talk the game granted, nobody walks in and nothing is overheard from the room until it ends; the partner may leave only by TC-2.6's rule, and a
 * whole-house gather (production) ends the talk. Roles only; fixtures built by state.
 */
const at = (day: number, hour: number): number => Math.round(((day - 1) * 24 + hour) * 60);
async function start(seed: number, user: string) {
  const reg = composeRuntime({ clock: new FakeClock(), seed }).registry as GameSessionRegistry;
  const mcp = reg.resolver()("player", user);
  await mcp.callTool("createCharacter", { playerName: "Wren Alder", seed, archetype: "floater" });
  return { mcp, sess: reg.sandboxFor(user).session as any };
}
function calm(sess: any): void {
  sess.live.premiereEntrance = undefined; sess.live.champagneCircle = undefined; sess.live.pending = undefined; sess.live.competition = undefined; sess.live.ceremony = undefined; sess.ceremonyBeat = null; sess.ceremonyHeld = null;
}
const put = (sess: any, id: string, room: string): void => { sess.presence.set(id, room); sess.presenceBase?.set(id, room); };

/** The player alone with ONE houseguest in the living room (a granted private talk), everyone else in the yard; an opted-in message is open and settled. */
async function privateTalk(seed: number, user: string) {
  const { mcp, sess } = await start(seed, user);
  await mcp.callTool("noteMessage", { messageId: "warm" });
  await mcp.callTool("noteMessage", { messageId: "m1", worldFirst: true });
  calm(sess);
  const me = sess.house.player.id as string;
  const npcs = sess.house.npcs.map((n: any) => n.id as string);
  const room = "living-room";
  put(sess, me, room);
  const a = npcs[0]!;
  for (const id of npcs) put(sess, id, id === a ? room : "backyard");
  for (const r of sess.live.routines?.[a] ?? []) r.strength = 0.2; // no hard slot: the partner is not pulled by a routine (that case has its own test)
  sess.noteConversationPartners([a]);
  expect(sess.live.talkHold, "the talk is granted").toMatchObject({ npc: a, private: true, room });
  sess.settleWorld({ messageId: "m1", worldFirst: true });
  return { mcp, sess, me, npcs, a, room: room as Room, others: npcs.filter((x: string) => x !== a) };
}
const thirds = (sess: any, me: string, a: string, room: string): string[] => [...sess.presence].filter(([id, r]: [string, string]) => r === room && id !== me && id !== a).map(([id]: [string, string]) => id);

describe("TC-2.7 crit 1: nobody else enters a granted private talk", () => {
  it("1,000 steps, ticks and attempted entries with a private talk open: no third houseguest is ever in the room", async () => {
    const { sess, me, a, room, others } = await privateTalk(41, "s5-lock");
    let t = at(2, 8), refused = 0, otherMoves = 0;
    for (let i = 0; i < 1000; i++) {
      t += 5 + (i % 13) * 6;
      sess.playerRoomTouches = [];
      otherMoves += sess.presenceStepForMinutes(5 + (i % 4) * 30, t).filter((m: any) => m.id !== a).length;
      if (i % 10 === 0) sess.presenceTick();
      if (i % 7 === 0) { // the engine tries to put someone in (a routine walk-in)
        const who = others[i % others.length]!;
        const ok = sess.engineMoveNpc(who, room, { category: "routine-personality", source: "walk-in" });
        expect(ok, `step ${i}`).toBe(false); refused++;
      }
      expect(thirds(sess, me, a, room), `step ${i}`).toEqual([]);
      expect(sess.presence.get(a), `step ${i}: the partner stays`).toBe(room);
      expect(sess.live.talkHold, `step ${i}: the talk stands`).toBeDefined();
    }
    expect(refused).toBeGreaterThan(100);
    expect(otherMoves, "the rest of the house goes on moving").toBeGreaterThan(20);
  }, 600_000);

  it("a narrated entry is refused, and the lock reads the same through the room getter", async () => {
    const { sess, a, room, others } = await privateTalk(42, "s5-lock-narrated");
    expect(sess.recordHouseguestMove(others[0], room).status).toBe("illegal");
    expect(sess.privateTalkRoom()).toBe(room);
    expect(sess.presence.get(a)).toBe(room);
  }, 120_000);

  it("a settle (waiting move, step) with the talk open lets nobody in; the settle's items name nobody entering", async () => {
    const { mcp, sess, me, a, room, others } = await privateTalk(43, "s5-lock-settle");
    for (let i = 2; i < 60; i++) {
      await mcp.callTool("noteMessage", { messageId: `m${i}`, worldFirst: true });
      const f = sess.turnFacts({ snapshotId: sess.settleWorld({ messageId: `m${i}`, worldFirst: true }).snapshotId });
      expect(thirds(sess, me, a, room), `message ${i}`).toEqual([]);
      expect(f.mustVoice.filter((m: any) => m.kind === "arrival" && others.includes(m.id))).toEqual([]);
      if (!sess.live.talkHold) break; // the talk lapsed by its own clock (hours): the lock is its length, not forever
      sess.noteConversationPartners([a]); // the talk goes on
    }
  }, 300_000);

  it("the partner may leave by TC-2.6's rule, and the talk ends with them (the room is open again)", async () => {
    const { mcp, sess, a, room } = await privateTalk(44, "s5-lock-leave");
    const dest = (HOUSE_ADJACENCY.get(room) as string[]).find((r) => !r.startsWith("bedroom") && r !== "hoh-room" && r !== "diary-room" && r !== "backyard" && sess.roomAccessFor(r, a) === "open")!;
    sess.live.routines = { ...(sess.live.routines ?? {}) }; sess.live.routines[a] = [...(sess.live.routines[a] ?? []), { slot: "evening", place: dest, action: "cook", company: "alone", strength: 0.99, source: "authored" }];
    sess.lastStepAbsMinute = 15 * 60 + 50; // this message's step crosses the start of the evening (16:00)
    await mcp.callTool("noteMessage", { messageId: "m2", worldFirst: true });
    const f = sess.turnFacts({ snapshotId: sess.settleWorld({ messageId: "m2", worldFirst: true }).snapshotId });
    expect(sess.presence.get(a)).toBe(dest);
    expect(f.mustVoice.find((m: any) => m.id === a)).toMatchObject({ kind: "departure", wasPartner: true });
    expect(sess.live.talkHold, "the talk ended with the partner").toBeUndefined();
    expect(sess.privateTalkRoom()).toBeUndefined();
  }, 120_000);
});

describe("TC-2.7: production wins over a private talk", () => {
  it("a whole-house gather ends the talk, and nobody is kept out of it by the lock", async () => {
    const { mcp, sess, me, a, room, others } = await privateTalk(45, "s5-lock-gather");
    await mcp.callTool("noteMessage", { messageId: "m2", worldFirst: true });
    // a nominations ceremony as the live scene (staged in the living room); a message clears the previous one, so it opens after it
    sess.live.pending = undefined; sess.live.competition = undefined; sess.live.ceremony = undefined; sess.live.champagneCircle = undefined; sess.live.finished = false;
    sess.ceremonyBeat = "nominations"; sess.ceremonyHeld = null;
    const f = sess.turnFacts({ snapshotId: sess.settleWorld({ messageId: "m2", worldFirst: true }).snapshotId });
    expect(sess.live.talkHold, "the talk ended").toBeUndefined();
    const here = new Set<string>(f.here);
    for (const o of others) expect(here.has(o) || sess.presence.get(o) === room, `${o} was gathered`).toBe(true);
    expect(sess.privateTalkRoom(), "the room is no longer locked").toBeUndefined();
    void me; void a;
  }, 120_000);
});

describe("TC-2.7 crit 2: nothing is overheard from the locked room", () => {
  const fixture = () => {
    const events = new InMemoryEventStore();
    const knowledge = new InMemoryKnowledgeService(events);
    events.record({ id: "scene:1", ts: 1, type: "conversation", initiator: npc(1), witnessSet: [npc(1), npc(2)], hidden: true, content: "two houseguests plot the week's votes in detail" });
    return { knowledge };
  };
  const occupancy = () => new Map<EntityId, Room>([[npc(1), "kitchen"], [npc(2), "kitchen"], [PLAYER, "living-room"], [npc(3), "dining-room"]]);
  it("the overhear step emits nothing and draws nothing for the locked room; any other room still carries", () => {
    let heardOpen = 0;
    for (let i = 0; i < 400; i++) {
      const { knowledge } = fixture();
      const rng = new SeededRandom(500 + i);
      const before = JSON.stringify(rng);
      const heard = rollOverhears({ eventId: "scene:1", room: "kitchen", content: "two houseguests plot the week's votes in detail", participants: [npc(1), npc(2)], occupancy: occupancy(), knowledge, rng, lockedRoom: "kitchen" });
      expect(heard).toEqual([]);
      expect(JSON.stringify(rng), "no draw").toBe(before);
      expect(knowledge.knownTo(PLAYER)).toEqual([]);
      const open = rollOverhears({ eventId: "scene:1", room: "kitchen", content: "two houseguests plot the week's votes in detail", participants: [npc(1), npc(2)], occupancy: occupancy(), knowledge: fixture().knowledge, rng: new SeededRandom(500 + i), lockedRoom: "bathroom" });
      if (open.length) heardOpen++;
    }
    expect(heardOpen, "the same scenes in an unlocked room are heard now and then").toBeGreaterThan(5);
  });
  it("the session reports a locked room only for an opted-in turn with a private talk open", async () => {
    const { mcp, sess, room } = await privateTalk(46, "s5-lock-room");
    expect(sess.privateTalkRoom()).toBe(room);
    await mcp.callTool("noteMessage", { messageId: "plain" }); // a message that does not opt in
    expect(sess.privateTalkRoom()).toBeUndefined();
  }, 120_000);
});
