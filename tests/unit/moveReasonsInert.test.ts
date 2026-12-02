import { describe, it, expect } from "vitest";
import { createHash } from "node:crypto";
import { composeRuntime } from "../../src/composition/runtime";
import { FakeClock } from "../../src/adapters/time/FakeClock";

/**
 * World first S3, setting off: a fixed fixture that drives every kind of engine move (a ceremony gather, a tour placement, the premiere's call to the circle, an approach, a walk-out, a private-talk hold, an hour plan,
 * bedtime and the ordinary tick) with NO message opting in gives the engine export and assembled prompt digests taken on the base branch (S1 as repaired) before S3 existed.
 */
async function run() {
  const seed = 43;
  const reg = composeRuntime({ clock: new FakeClock(), seed }).registry as any;
  const mcp = reg.resolver()("player", "s3-inert");
  await mcp.callTool("createCharacter", { playerName: "Wren Alder", seed, archetype: "floater" });
  const sb = reg.sandboxFor("s3-inert");
  const sess = sb.session as any;
  const me = sess.house.player.id as string;
  const prompts: string[] = [];
  for (let i = 1; i <= 36; i++) {
    await mcp.callTool("noteMessage", { messageId: `m${i}` });
    const ids = sess.livingIds().filter((x: string) => x !== me) as string[];
    if (i === 4) { sess.live.pending = undefined; sess.live.competition = undefined; sess.live.ceremony = undefined; sess.live.champagneCircle = undefined; sess.ceremonyBeat = "nominations"; sess.ceremonyHeld = null; sess.gatherForCeremony(true); }
    if (i === 8) sess.engineMoveNpc(ids[0], "kitchen", { category: "show-pacing", source: "tour" });
    if (i === 10) sess.engineMoveNpc(ids[1], "living-room", { category: "show-pacing", source: "premiere-circle" });
    if (i === 12) sess.engineMoveNpc(ids[2], sess.presence.get(me), { category: "summoned", source: "approach" }, { base: true });
    if (i === 14) sess.engineMoveNpc(ids[3], "hallway", { category: "scheme", source: "walk-in" });
    if (i === 16) sess.live.talkHold = { npc: ids[4], room: "lounge", until: sess.absHour() + 2, private: true };
    if (i % 6 === 0) sess.presenceTick();
    if (i % 5 === 0) { sess.live.nightDepth = (sess.live.nightDepth ?? 8) + 1; sess.houseLifeStretch(sb.engine.events, ids, i); }
    if (i === 30) sess.seatInOwnBeds(ids);
    if (i % 12 === 0) prompts.push(sess.getMomentPrompt({ moment: "social" }).systemPrompt);
  }
  const h = (x: string) => createHash("sha256").update(x).digest("hex");
  return { e: h(JSON.stringify(sess.snapshot())), p: h(prompts.join("\n--\n")), n: sess.roomEventLog ? sess.roomEventLog().length : -1 };
}
describe("world first off: every kind of move is inert", () => {
  // ORW-1154: export digest re-pinned (sleepers now sit in their own beds on every tick of a played game; removing that one line restores the old digest; prompt digest unchanged).
  // ORW-1197: prompt digest re-pinned (premiere prompt text edited; the engine export digest "e" is unchanged).
  // ORW-1349: prompt digest re-pinned (the game context now states what is coming up when no brief does; "e" unchanged).
  it("keeps the pinned digests and records nothing", async () => {
    const a = await run();
    console.log("PIN", a.e, a.p);
    expect(a.n === -1 || a.n === 0).toBe(true);
    expect({ e: a.e, p: a.p }).toEqual({ e: "071fb96c7ccf3e01a77624fd8ff13fe3acff69b5de34223144f8e46276da4a6d", p: "b9d812f81bdb79cb18cd3cd417b7a42d37482c4c80dd214641a4064cc2d10f59" });
  }, 120_000);
});
