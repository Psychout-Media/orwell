import { describe, it, expect } from "vitest";
import { GameSessionRegistry } from "../../src/composition/registry";
import { composeRuntime } from "../../src/composition/runtime";
import { FakeClock } from "../../src/adapters/time/FakeClock";
import { PLAYER } from "../../src/domain/ids";
import type { Room } from "../../src/domain/house";
import { TALK_WALK_IN } from "../../src/engine/talkWalkIn";
import type { AskToTalkAloneResult } from "../../src/ports/GameSession";

/**
 * ORW-1599: "only the two, the moment they arrive" (ORW-836, ORW-1523) failed on a played season for two reasons, both fixed here. Staged by hand on the live runtime; roles only.
 * 1. The player's walk to the private room persists, and on the live runtime that commit can run the movement tick. The houseguest who said yes was placed AFTER the walk, so at that
 *    tick the hold read as "the partner left" (ORW-1194) and was dropped, and the tick seated others in the room.
 * 2. The nosy drift-in (ORW-1523) did not keep the arrival window: a talk begun just under a quarter-hour mark (or at a start hour a hair under the mark in floating point) had its
 *    first drift-in in the very tick of the arrival.
 */
async function staged(user: string) {
  const seed = 5;
  const reg = composeRuntime({ clock: new FakeClock(), seed }).registry as GameSessionRegistry;
  const mcp = reg.resolver()("player", user);
  await mcp.callTool("createCharacter", { playerName: "P", seed, archetype: "floater" });
  const sess = reg.sandboxFor(user).session as any; // eslint-disable-line @typescript-eslint/no-explicit-any
  await mcp.callTool("noteMessage", { messageId: "warm" });
  sess.live.premiereEntrance = undefined; sess.live.champagneCircle = undefined; sess.live.pending = undefined; sess.live.competition = undefined; sess.ceremonyBeat = null; sess.ceremonyHeld = null;
  const npcs = sess.house.npcs.map((n: { id: string }) => n.id) as string[];
  const partner = npcs[0]!;
  const put = (id: string, room: Room): void => { sess.presence.set(id, room); sess.presenceBase?.set(id, room); };
  sess.awakeNow = () => new Set([PLAYER, ...npcs]);
  const e = sess.rel.edge(partner, PLAYER); e.trust = 0.9; e.affinity = 0.9; e.threat = 0.1;
  return { mcp, sess, npcs, partner, put };
}
const inRoom = (sess: any, room: string): string[] => [...(sess.presence as Map<string, string>)].filter(([, r]) => r === room).map(([id]) => id).sort(); // eslint-disable-line @typescript-eslint/no-explicit-any

describe("ORW-1599: the private room holds only the two the moment they arrive", () => {
  it("the houseguest is in the room, and the hold stands, at every save the ask makes (the player's walk included)", async () => {
    const { mcp, sess, npcs, partner, put } = await staged("orw1599-walk");
    put(PLAYER, "living-room");
    for (const id of npcs) put(id, "living-room");
    const saves: Array<{ player: string; partner: string; hold: boolean }> = [];
    const persist = sess.persist.bind(sess);
    let asking = false;
    sess.persist = () => { if (asking) saves.push({ player: sess.presence.get(PLAYER), partner: sess.presence.get(partner), hold: !!sess.live.talkHold }); return persist(); };
    asking = true;
    const r = (await mcp.callTool("askToTalkAlone", { npcId: partner })) as AskToTalkAloneResult;
    asking = false;
    expect(r.outcome).toBe("accepted");
    expect(r.room).not.toBe("living-room");
    expect(saves.length).toBeGreaterThan(1); // the walk's own save, then the ask's
    for (const s of saves) expect(s, "a save (and the tick it may run) sees the partner already in the room and the hold standing").toEqual({ player: r.room, partner: r.room, hold: true });
    expect(sess.live.talkHold?.npc).toBe(partner);
    expect(inRoom(sess, r.room!)).toEqual([PLAYER, partner].sort());
  }, 120_000);

  it("nobody drifts in while the two are still arriving, even across a quarter-hour mark; once the window has passed they may", async () => {
    const { sess, npcs, partner, put } = await staged("orw1599-drift");
    const room: Room = "bathroom"; // next to the living room, where everyone else is
    put(PLAYER, room); put(partner, room);
    for (const id of npcs.slice(1)) put(id, "living-room");
    sess.talkSheetOf = () => ({ nosiness: 1, candor: 0.5 }); // everyone as nosy as can be: the window, not the dice, is what keeps them out
    sess.noteConversationPartners([partner], "strategy"); // ORW-1604: a talk is private only when its scene is (a casual chat is not)
    expect(sess.live.talkHold).toMatchObject({ npc: partner, room, private: true });
    const now = sess.absHour();
    const mark = Math.ceil(now / TALK_WALK_IN.slotHours) * TALK_WALK_IN.slotHours;
    sess.live.nightDepth += mark + 0.01 - now; // a hair past a quarter-hour mark
    sess.live.talkHold.until = sess.absHour() + 2;
    sess.live.talkHold.since = sess.absHour() - 0.02; // begun just before the mark: a new slot, but still arriving
    expect(sess.talkWalkInSweep()).toEqual([]);
    expect(inRoom(sess, room)).toEqual([PLAYER, partner].sort());
    sess.live.talkHold.since = sess.absHour() - (TALK_WALK_IN.arriveHours + 0.01); // the same mark crossed, the window passed
    expect(sess.talkWalkInSweep().length, "a nosy neighbour may drift in now (the control)").toBe(1);
  }, 120_000);

  it("a walk two rooms long keeps the arrival protection through its own save, across a quarter-hour mark", async () => {
    const { mcp, sess, npcs, partner, put } = await staged("orw1599-long-walk");
    put(PLAYER, "kitchen"); put(partner, "kitchen");
    for (const id of npcs.slice(1)) put(id, "living-room"); // next to the bathroom, two rooms from the kitchen
    sess.talkSheetOf = () => ({ nosiness: 1, candor: 0.5 }); // everyone as nosy as can be: the window, not the dice, is what keeps them out
    sess.setPerConversationClockEnabled(true);
    const start = sess.absHour();
    const mark = (Math.floor(start / TALK_WALK_IN.slotHours) + 2) * TALK_WALK_IN.slotHours;
    sess.live.nightDepth += mark - 0.01 - start; // a hair under a quarter-hour mark: the walk crosses it
    const before = sess.absHour();
    const saves: Array<{ walked: number; others: string[] }> = [];
    const persist = sess.persist.bind(sess);
    let asking = false;
    sess.persist = () => {
      const out = persist();
      if (asking) saves.push({ walked: sess.absHour() - before, others: inRoom(sess, "bathroom").filter((id) => id !== PLAYER && id !== partner) });
      return out;
    };
    asking = true;
    const r = (await mcp.callTool("askToTalkAlone", { npcId: partner, room: "bathroom" })) as AskToTalkAloneResult;
    asking = false;
    expect(r.outcome).toBe("accepted");
    expect(r.room).toBe("bathroom");
    expect(saves.length).toBeGreaterThan(1); // the walk's own save, then the ask's
    expect(Math.max(...saves.map((s) => s.walked)), "the walk takes longer than the arrival window").toBeGreaterThan(TALK_WALK_IN.arriveHours);
    for (const s of saves) expect(s.others, "nobody else is in the room at any save of the ask").toEqual([]);
    expect(inRoom(sess, "bathroom")).toEqual([PLAYER, partner].sort());
  }, 120_000);

  it("ORW-1629: a kept-out houseguest whose entrance is refused outright is not forgotten; they come in at a later stretch", async () => {
    const { sess, npcs, partner, put } = await staged("orw1629-refused");
    const room: Room = "bathroom";
    const visitor = npcs[1]!;
    put(PLAYER, room); put(partner, room);
    for (const id of npcs.slice(1)) put(id, "living-room");
    sess.noteConversationPartners([partner], "strategy");
    expect(sess.live.talkHold).toMatchObject({ npc: partner, room, private: true });
    sess.live.talkHold.until = sess.absHour() + 4;
    sess.live.talkHold.since = sess.absHour() - (TALK_WALK_IN.arriveHours + 0.5); // the arrival window has passed
    sess.live.talkHold.deferred = [visitor]; // kept out while the two arrived
    const real = sess.engineMoveNpc.bind(sess);
    let refuse = true;
    sess.engineMoveNpc = (...a: unknown[]) => (refuse ? false : real(...a)); // refused outright (nothing queued), as a summons or a closed door does
    sess.talkWalkInSweep();
    expect(sess.live.talkHold.deferred, "the refused visitor still waits").toEqual([visitor]);
    refuse = false;
    const moves = sess.talkWalkInSweep();
    expect(moves.some((m: { id: string }) => m.id === visitor), "at a later stretch the visitor comes in").toBe(true);
  }, 120_000);
});
