import { describe, it, expect } from "vitest";
import { GameSessionRegistry } from "../../src/composition/registry";
import { composeRuntime } from "../../src/composition/runtime";
import { FakeClock } from "../../src/adapters/time/FakeClock";

/**
 * ORW-1689 (ORW-1696): a houseguest who comes into the player's room already asleep is told once, as a fixed "arrived asleep, must voice" line, through the real session's world-block build (not only the pure builder),
 * and is listed in the prompt's must-voice items as an asleep arrival. They are never "walking in". Roles only.
 */
describe("an arrival who is asleep, through the real world-block build", () => {
  it("is one fixed line, must-voice, never a walk-in", async () => {
    const user = "w1689";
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
    const me = sess.house.player.id as string;
    const mine = sess.presence.get(me) as string;
    const npc = sess.house.npcs.map((n: any) => n.id as string).find((id: string) => sess.presence.get(id) !== mine && !sess.notYetArrived?.()?.has(id));
    await mcp.callTool("noteMessage", { messageId: "m2", worldFirst: true });
    sess.deferredRoomMoves.push({ id: npc, to: mine, cause: { category: "routine-personality", source: "test" }, queuedAt: "m2", from: sess.presence.get(npc) });
    let turnedIn = false; // they walk in awake, then turn in before the picture is frozen: the player never saw them arrive awake
    const awake = sess.awakeNow.bind(sess);
    sess.awakeNow = () => { const s = awake(); if (!turnedIn) return s; const out = new Set<string>(s ?? sess.house.npcs.map((n: any) => n.id)); out.delete(npc); return out; };
    const flush = sess.flushDeferredRoomMoves.bind(sess);
    sess.flushDeferredRoomMoves = (...a: unknown[]) => { const r = flush(...a); turnedIn = true; return r; };
    expect(sess.presence.get(npc)).not.toBe(mine);
    const v = sess.settleWorld({ messageId: "m2", worldFirst: true });
    const p = sess.getMomentPrompt({ moment: "social", worldFirst: true, snapshotId: v.snapshotId });
    const name = sess.nameOf(npc) as string;
    expect(p.worldBlock).toContain(`Asleep here with you (arrived asleep, must voice): ${name}.`);
    expect(p.worldBlock).not.toContain(`${name} walks in`);
    expect((p.worldBlock as string).split("\n").filter((l) => l.startsWith("Arrived this turn")).join(" ")).not.toContain(name); // another houseguest may walk in awake; this one is not in that line
    expect(p.worldBlockItems?.mustVoice).toContainEqual({ name, kind: "arrival", asleep: true });
  });
});
