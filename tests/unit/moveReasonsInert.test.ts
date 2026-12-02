import { describe, it, expect } from "vitest";
import { composeRuntime } from "../../src/composition/runtime";
import { FakeClock } from "../../src/adapters/time/FakeClock";

/**
 * World first S3, setting off: a fixed fixture that drives every kind of engine move (a ceremony gather, a tour placement, the premiere's call to the circle, an approach, a walk-out, a private-talk hold, an hour plan,
 * bedtime and the ordinary tick) with NO message opting in records nothing and is the same run whether the opt-in is absent or explicitly false. ORW-480 (the #3632 way): no pinned digest of the
 * export or prompt text (other branches change both, e.g. the dealt cast); the same fixture is compared across modes in one test run, and an opted-in run is the control that shows the opt-in does something.
 */
type Mode = "absent" | "false" | "optin";
const optArgs = (m: Mode): { worldFirst?: boolean } => (m === "absent" ? {} : { worldFirst: m === "optin" });
async function run(mode: Mode = "absent") {
  const seed = 43;
  const reg = composeRuntime({ clock: new FakeClock(), seed }).registry as any;
  const mcp = reg.resolver()("player", "s3-inert");
  await mcp.callTool("createCharacter", { playerName: "Wren Alder", seed, archetype: "floater" });
  const sb = reg.sandboxFor("s3-inert");
  const sess = sb.session as any;
  const me = sess.house.player.id as string;
  const prompts: string[] = [];
  for (let i = 1; i <= 36; i++) {
    await mcp.callTool("noteMessage", { messageId: `m${i}`, ...optArgs(mode) });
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
  return { e: JSON.stringify(sess.snapshot()), p: prompts.join("\n--\n"), n: sess.roomEventLog ? sess.roomEventLog().length : -1 };
}
describe("world first off: every kind of move is inert", () => {
  it("records nothing, and the run is the same with the opt-in absent or false (an opted-in run is the control)", async () => {
    const a = await run("absent");
    const b = await run("false");
    expect(a.n === -1 || a.n === 0).toBe(true);
    expect(b.e === a.e, "the engine export is the same with the opt-in absent or false").toBe(true);
    expect(b.p === a.p, "every assembled prompt is the same with the opt-in absent or false").toBe(true);
    const c = await run("optin");
    expect(c.n > 0 || c.e !== a.e, "the control: opting in records or changes something, so the comparison cannot pass by the opt-in doing nothing").toBe(true);
  }, 120_000);
});
