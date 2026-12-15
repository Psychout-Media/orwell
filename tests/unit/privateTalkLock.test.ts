import { describe, it, expect } from "vitest";
import { GameSessionRegistry } from "../../src/composition/registry";
import { composeRuntime } from "../../src/composition/runtime";
import { FakeClock } from "../../src/adapters/time/FakeClock";
import { HOUSE_ADJACENCY, type Room } from "../../src/domain/house";

/**
 * World first, slice S5 (ORW-1247 / TC-2.6): the partner of a one-to-one talk leaves only by their own routine's rule, and a whole-house gather (production) ends the talk. The TC-2.7 room lock is gone (ORW-1523,
 * tests/unit/privateTalkWalkIn1523.test.ts). Roles only; fixtures built by state.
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
  sess.noteConversationPartners([a], "strategy");
  expect(sess.live.talkHold, "the talk is granted").toMatchObject({ npc: a, private: true, room });
  sess.settleWorld({ messageId: "m1", worldFirst: true });
  return { mcp, sess, me, npcs, a, room: room as Room, others: npcs.filter((x: string) => x !== a) };
}

describe("TC-2.6: the partner of a one-to-one talk", () => {
  it("the partner may leave by TC-2.6's rule, and the talk ends with them (the talk is over)", async () => {
    const { mcp, sess, a, room } = await privateTalk(44, "s5-lock-leave");
    const dest = (HOUSE_ADJACENCY.get(room) as string[]).find((r) => !r.startsWith("bedroom") && r !== "hoh-room" && r !== "diary-room" && r !== "backyard" && sess.roomAccessFor(r, a) === "open")!;
    sess.live.routines = { ...(sess.live.routines ?? {}) }; sess.live.routines[a] = [...(sess.live.routines[a] ?? []), { slot: "evening", place: dest, action: "cook", company: "alone", strength: 0.99, source: "authored" }];
    sess.lastStepAbsMinute = 15 * 60 + 50; // this message's step crosses the start of the evening (16:00)
    await mcp.callTool("noteMessage", { messageId: "m2", worldFirst: true });
    const f = sess.turnFacts({ snapshotId: sess.settleWorld({ messageId: "m2", worldFirst: true }).snapshotId });
    expect(sess.presence.get(a)).toBe(dest);
    expect(f.mustVoice.find((m: any) => m.id === a)).toMatchObject({ kind: "departure", wasPartner: true });
    expect(sess.live.talkHold, "the talk ended with the partner").toBeUndefined();
  }, 120_000);
});

describe("TC-2.7: production wins over a private talk", () => {
  it("a whole-house gather ends the talk, and the house is gathered", async () => {
    const { mcp, sess, me, a, room, others } = await privateTalk(45, "s5-lock-gather");
    await mcp.callTool("noteMessage", { messageId: "m2", worldFirst: true });
    // a nominations ceremony as the live scene (staged in the living room); a message clears the previous one, so it opens after it
    sess.live.pending = undefined; sess.live.competition = undefined; sess.live.ceremony = undefined; sess.live.champagneCircle = undefined; sess.live.finished = false;
    sess.ceremonyBeat = "nominations"; sess.ceremonyHeld = null;
    const f = sess.turnFacts({ snapshotId: sess.settleWorld({ messageId: "m2", worldFirst: true }).snapshotId });
    expect(sess.live.talkHold, "the talk ended").toBeUndefined();
    const here = new Set<string>(f.here);
    for (const o of others) expect(here.has(o) || sess.presence.get(o) === room, `${o} was gathered`).toBe(true);
    void me; void a;
  }, 120_000);
});
