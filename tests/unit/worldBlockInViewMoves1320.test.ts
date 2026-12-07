import { describe, it, expect } from "vitest";
import { GameSessionRegistry } from "../../src/composition/registry";
import { composeRuntime } from "../../src/composition/runtime";
import { FakeClock } from "../../src/adapters/time/FakeClock";
import { renderableCues } from "../../src/engine/roomEvents";
import { HOUSE_ROOMS } from "../../src/domain/house";

/**
 * ORW-1320 (TC-6.3; ADR 0023 step 1): what the player can see happening in a room in view reaches the narrator as an event with its public cue ("just moved: <name> <cue>"), not only as a list of names.
 * A move into a room the player cannot see is never in the block; the hidden reason of a move never is. Roles only: names come from the seeded cast.
 */
async function setup(user: string) {
  const reg = composeRuntime({ clock: new FakeClock(), seed: 23 }).registry as GameSessionRegistry;
  const mcp = reg.resolver()("player", user);
  await mcp.callTool("createCharacter", { playerName: "The Player", seed: 23, archetype: "floater" });
  const sess = reg.sandboxFor(user).session as any;
  await mcp.callTool("noteMessage", { messageId: "warm" });
  await mcp.callTool("noteMessage", { messageId: "m1", worldFirst: true });
  const live = sess.live;
  live.premiereEntrance = undefined; live.champagneCircle = undefined; live.pending = undefined; live.competition = undefined; live.ceremony = undefined; sess.ceremonyBeat = null; sess.ceremonyHeld = null;
  for (const [id, room] of sess.presenceBase ?? []) if (sess.presence.has(id)) sess.presence.set(id, room);
  sess.settleWorld({ messageId: "m1", worldFirst: true });
  return { mcp, sess };
}

describe("a houseguest who goes into a room in view is something that happens, with a public cue", () => {
  it("the move shows as 'just moved: <name> <cue>' under that room; the cue is from the fixed table; the hidden reason is not in the block", async () => {
    const { mcp, sess } = await setup("v1320-a");
    const me = sess.house.player.id as string;
    const mine = sess.presence.get(me) as string;
    const near = (sess.whereabouts().nearby as Array<{ room: string }>).map((n) => n.room);
    expect(near.length, "a room in view").toBeGreaterThan(0);
    const target = near[0]!;
    const npc = sess.house.npcs.map((n: any) => n.id as string).find((id: string) => sess.presence.get(id) !== mine && sess.presence.get(id) !== target && !sess.notYetArrived?.()?.has(id));
    await mcp.callTool("noteMessage", { messageId: "m2", worldFirst: true });
    expect(sess.engineMoveNpc(npc, target, { category: "scheme", source: "test" })).toBe(true);
    const v = sess.settleWorld({ messageId: "m2", worldFirst: true });
    const p = sess.getMomentPrompt({ moment: "social", worldFirst: true, snapshotId: v.snapshotId });
    const ev = sess.roomEventLog().filter((e: any) => e.id === npc).pop();
    expect(ev).toBeDefined();
    expect(renderableCues(sess.live.houseTheme)).toContain(ev.cue);
    expect(p.worldBlock).toContain(`just moved: ${sess.nameOf(npc)} ${ev.cue}`);
    expect(p.worldBlock, "the hidden reason category is never said").not.toMatch(/scheme|agenda|category|reason/i);
  });

  it("a move into a room the player cannot see is not in the block", async () => {
    const { mcp, sess } = await setup("v1320-b");
    const me = sess.house.player.id as string;
    const mine = sess.presence.get(me) as string;
    const visible = new Set<string>([mine, ...(sess.whereabouts().nearby as Array<{ room: string }>).map((n) => n.room)]);
    const hidden = (HOUSE_ROOMS as readonly string[]).find((r) => !visible.has(r) && r !== "diary-room");
    expect(hidden, "a room out of view").toBeDefined();
    const npc = sess.house.npcs.map((n: any) => n.id as string).find((id: string) => !visible.has(sess.presence.get(id)) && sess.presence.get(id) !== hidden && !sess.notYetArrived?.()?.has(id));
    await mcp.callTool("noteMessage", { messageId: "m2", worldFirst: true });
    expect(sess.engineMoveNpc(npc, hidden, { category: "routine-personality", source: "test" })).toBe(true);
    const v = sess.settleWorld({ messageId: "m2", worldFirst: true });
    const p = sess.getMomentPrompt({ moment: "social", worldFirst: true, snapshotId: v.snapshotId });
    expect(p.worldBlock).not.toContain(`${sess.nameOf(npc)} heads`);
    expect(p.worldBlock).not.toContain(`just moved: ${sess.nameOf(npc)}`);
  });

  it("the move is stated for the message it happened in only: the next message's block does not repeat it", async () => {
    const { mcp, sess } = await setup("v1320-c");
    const me = sess.house.player.id as string;
    const mine = sess.presence.get(me) as string;
    const target = (sess.whereabouts().nearby as Array<{ room: string }>)[0]!.room;
    const npc = sess.house.npcs.map((n: any) => n.id as string).find((id: string) => sess.presence.get(id) !== mine && sess.presence.get(id) !== target && !sess.notYetArrived?.()?.has(id));
    await mcp.callTool("noteMessage", { messageId: "m2", worldFirst: true });
    sess.engineMoveNpc(npc, target, { category: "routine-personality", source: "test" });
    const v2 = sess.settleWorld({ messageId: "m2", worldFirst: true });
    expect(sess.getMomentPrompt({ moment: "social", worldFirst: true, snapshotId: v2.snapshotId }).worldBlock, "non-vacuous: stated in the message it happened in").toContain(`just moved: ${sess.nameOf(npc)}`);
    await mcp.callTool("noteMessage", { messageId: "m3", worldFirst: true });
    const v = sess.settleWorld({ messageId: "m3", worldFirst: true });
    const p = sess.getMomentPrompt({ moment: "social", worldFirst: true, snapshotId: v.snapshotId });
    // ORW-1444: the houseguest may make a NEW move of their own at the next settle (the minute step, after the held planned walks); only the first move must not be stated again
    const first = sess.roomEventLog().find((e: any) => e.id === npc && e.msg === "m2");
    expect(first, "the m2 move is in the log").toBeDefined();
    expect(p.worldBlock ?? "").not.toContain(`just moved: ${sess.nameOf(npc)} ${first.cue}`);
  });
});
