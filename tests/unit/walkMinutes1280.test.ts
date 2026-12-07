import { describe, it, expect } from "vitest";
import { GameSessionRegistry } from "../../src/composition/registry";
import { composeRuntime } from "../../src/composition/runtime";
import { FakeClock } from "../../src/adapters/time/FakeClock";
import { walkMinutes } from "../../src/engine/walkCost";
import { MINUTES_PER_MESSAGE, WALK_MINUTES_PER_ROOM } from "../../src/engine/sleepConstants";

/**
 * ORW-1280 (owner ruling 2026-12-06): walking costs 2 game minutes per room the player walks through, on top of the flat message step, and the houseguests' walks cost the same.
 * Roles only.
 */
async function start(seed: number, user: string) {
  const reg = composeRuntime({ clock: new FakeClock(), seed }).registry as GameSessionRegistry;
  const mcp = reg.resolver()("player", user);
  await mcp.callTool("createCharacter", { playerName: "The Player", seed, archetype: "floater" });
  const sess = reg.sandboxFor(user).session as any;
  return { mcp, sess };
}
const open = (m: string) => ({ messageId: m, worldFirst: true });
const minuteOf = (sess: any): number => Math.round(sess.inGameAbsHour() * 60);

/** A played turn in the living room with the clock running and no whole-house event open. */
async function turn(seed: number, user: string) {
  const { mcp, sess } = await start(seed, user);
  await mcp.callTool("noteMessage", { messageId: "warm" });
  await mcp.callTool("noteMessage", open("m1"));
  sess.live.pending = undefined; sess.live.competition = undefined; sess.live.ceremony = undefined; sess.live.champagneCircle = undefined; sess.live.finished = false; sess.ceremonyBeat = null;
  const me = sess.house.player.id as string;
  const [npc] = sess.house.npcs.map((n: any) => n.id as string);
  const put = (id: string, room: string) => { sess.presence.set(id, room); sess.presenceBase?.set(id, room); };
  put(me, "living-room");
  sess.awakeNow = () => new Set(sess.house.npcs.map((n: any) => n.id));
  sess.talkAloneConsent = () => true;
  expect(sess.live.nightDepth, "the clock is running").toBeTypeOf("number");
  return { mcp, sess, me, npc: npc!, put };
}

describe("ORW-1280 the walk cost", () => {
  it("is 2 minutes per room entered: next door 2, two rooms 4, four rooms 8, the same room nothing", () => {
    expect(WALK_MINUTES_PER_ROOM).toBe(2);
    expect(walkMinutes("living-room", "kitchen")).toBe(2);
    expect(walkMinutes("living-room", "bedroom-a")).toBe(4);
    expect(walkMinutes("backyard", "bedroom-a")).toBe(8);
    expect(walkMinutes("kitchen", "kitchen")).toBe(0);
  });

  it("a walk of two rooms moves the clock 4 minutes and joins this turn's settle minutes (5 + 4)", async () => {
    const { sess } = await turn(71, "w-a");
    const before = minuteOf(sess);
    sess.movePlayer("bedroom-a");
    expect(minuteOf(sess) - before).toBe(4);
    expect(sess.settleWorld(open("m1")).minutes).toBe(MINUTES_PER_MESSAGE + 4);
  });

  it("the player's own words walking them cost the same, once, and a repeat moves nothing", async () => {
    const { sess } = await turn(72, "w-b");
    const before = minuteOf(sess);
    sess.resolvePlayerMove({ text: "I go to the kitchen", idempotencyKey: "k1" });
    sess.resolvePlayerMove({ text: "I go to the kitchen", idempotencyKey: "k1" });
    sess.movePlayer("kitchen");
    expect(minuteOf(sess) - before).toBe(2);
  });

  it("a nap bills the walk to bed on top of the slept span", async () => {
    const { sess, me } = await turn(73, "w-c");
    sess.live.premiereEntrance = undefined; sess.inPremiere = () => false;
    sess.live.nightDepth = 9; sess.live.timeOfDay = "morning";
    sess.setNapEnabled?.(true); sess.napEnabled = true;
    const before = minuteOf(sess);
    const v = sess.nap({ hours: 1 });
    expect(v.ok, JSON.stringify(v)).toBe(true);
    const walked = walkMinutes("living-room", sess.presence.get(me));
    expect(walked).toBeGreaterThan(0);
    expect(v.slept).toBe(1);
    expect(minuteOf(sess) - before).toBe(60 + walked);
  });

  it("a houseguest called from four rooms away takes 8 minutes: not there after one 5-minute message, there after two", async () => {
    const { mcp, sess, me, npc, put } = await turn(74, "w-d");
    put(me, "backyard"); put(npc, "bedroom-a");
    expect(sess.summonHouseguest({ id: npc, messageId: "m1" }).outcome).toBe("on-the-way");
    sess.settleWorld(open("m1"));
    await mcp.callTool("noteMessage", open("m2"));
    sess.settleWorld(open("m2"));
    expect(sess.presence.get(npc), "5 of the 8 minutes walked").not.toBe("backyard");
    await mcp.callTool("noteMessage", open("m3"));
    sess.settleWorld(open("m3"));
    expect(sess.presence.get(npc)).toBe(sess.presence.get(me));
  });

  it("a houseguest two rooms away (4 minutes) arrives at the next settle, as before", async () => {
    const { mcp, sess, me, npc, put } = await turn(75, "w-e");
    put(npc, "bedroom-b");
    expect(sess.summonHouseguest({ id: npc, messageId: "m1" }).outcome).toBe("on-the-way");
    sess.settleWorld(open("m1"));
    await mcp.callTool("noteMessage", open("m2"));
    sess.settleWorld(open("m2"));
    expect(sess.presence.get(npc)).toBe(sess.presence.get(me));
  });
});
