import { describe, it, expect } from "vitest";
import { GameSessionRegistry } from "../../src/composition/registry";
import { composeRuntime } from "../../src/composition/runtime";
import { FakeClock } from "../../src/adapters/time/FakeClock";
import { MOVE_SHARE_BOUNDS, MOVE_SHARE_MIN_SAMPLE, overShareBound } from "../../src/engine/roomEvents";
import { endHeldNight } from "../support/heldNight";

/** ORW-1282 (TC-2.5): each wander category's share of a game day's moves stays within a configured bound, and the finished day's counts reach the season accuracy report. */
async function start(seed: number, user: string) {
  const rt = composeRuntime({ clock: new FakeClock(), seed });
  const reg = rt.registry as GameSessionRegistry;
  const mcp = reg.resolver()("player", user);
  await mcp.callTool("createCharacter", { playerName: "Wren Alder", seed, archetype: "floater" });
  const sess = (reg.sandboxFor(user) as any).session as any;
  await mcp.callTool("noteMessage", { messageId: "warm" });
  return { mcp, sess };
}
/** One opted-in message and a houseguest who can be moved out of the player's sight. */
async function openTurn(user: string) {
  const g = await start(11, user);
  await g.mcp.callTool("noteMessage", { messageId: "m1", worldFirst: true });
  const me = g.sess.house.player.id as string;
  const npc = g.sess.livingIds().find((i: string) => i !== me) as string;
  g.sess.presence.set(me, "living-room");
  g.sess.presence.set(npc, "backyard");
  return { ...g, npc };
}
const wander = (sess: any, npc: string, to: string, category: string, source = "minute-step") => sess.engineMoveNpc(npc, to, { category, source }) as boolean;

describe("the share bound (pure)", () => {
  it("bounds only the wander categories that can wait", () => {
    expect(Object.keys(MOVE_SHARE_BOUNDS).sort()).toEqual(["scarcity", "scheme"]);
  });
  it("says nothing before the day has enough moves", () => {
    expect(overShareBound({ scheme: MOVE_SHARE_MIN_SAMPLE - 1 }, "scheme")).toBe(false);
  });
  it("holds the move that would carry a category past its bound", () => {
    expect(overShareBound({ scheme: 20, "routine-personality": 5 }, "scheme")).toBe(true);
    expect(overShareBound({ scheme: 10, "routine-personality": 15 }, "scheme")).toBe(false);
    expect(overShareBound({ scarcity: 8, "routine-personality": 20 }, "scarcity")).toBe(true);
    expect(overShareBound({ scheme: 99 }, "routine-personality")).toBe(false);
  });
  it("production and summons do not dilute the share", () => {
    expect(overShareBound({ scheme: 20, "routine-personality": 5, "show-pacing": 500, summoned: 50 }, "scheme")).toBe(true);
  });
});

describe("the mover keeps the bound (TC-2.5)", () => {
  it("holds a wander over the bound; routine, production and approaches still move", async () => {
    const { sess, npc } = await openTurn("sh-hold");
    sess.moveDay = { day: sess.live.dayNumber ?? 1, byCategory: { scheme: 30, "routine-personality": 5 }, held: 0 };
    expect(wander(sess, npc, "kitchen", "scheme")).toBe(false);
    expect(sess.presence.get(npc)).toBe("backyard");
    expect(sess.moveDay.held).toBe(1);
    expect(wander(sess, npc, "kitchen", "routine-personality")).toBe(true);
    expect(wander(sess, npc, "backyard", "show-pacing", "tour")).toBe(true);
    expect(wander(sess, npc, "kitchen", "scheme", "walk-in")).toBe(true);
  });
  it("a new game day starts a new count and keeps the finished one", async () => {
    const { sess, npc } = await openTurn("sh-roll");
    const day = sess.live.dayNumber ?? 1;
    sess.moveDay = { day, byCategory: { scheme: 30, "routine-personality": 5 }, held: 2 };
    sess.live.dayNumber = day + 1;
    expect(wander(sess, npc, "kitchen", "scheme")).toBe(true);
    expect(sess.moveDay).toEqual({ day: day + 1, byCategory: { scheme: 1 }, held: 0 });
    expect(sess.closedMoveDay).toEqual({ day, byCategory: { scheme: 30, "routine-personality": 5 }, held: 2 });
  });
  it("the settle hands over the finished day as counts only, and a save keeps both", async () => {
    const { mcp, sess } = await openTurn("sh-view");
    const day = sess.live.dayNumber ?? 1;
    expect(sess.settleWorld({ messageId: "m1", worldFirst: true }).moveDay).toBeUndefined();
    sess.moveDay = { day: day - 1, byCategory: { scheme: 3, "show-pacing": 4 }, held: 1 };
    await mcp.callTool("noteMessage", { messageId: "m2", worldFirst: true });
    const view = sess.settleWorld({ messageId: "m2", worldFirst: true });
    expect(view.moveDay).toEqual({ day: day - 1, byCategory: { scheme: 3, "show-pacing": 4 }, held: 1 });
    const saved = JSON.parse(JSON.stringify(sess.snapshot()));
    expect(saved.worldFirst.closedMoveDay).toEqual(view.moveDay);
    const tally = JSON.parse(JSON.stringify(sess.moveDay));
    sess.closedMoveDay = null; sess.moveDay = null;
    sess.restore(saved);
    expect(sess.closedMoveDay).toEqual(view.moveDay);
    expect(sess.moveDay).toEqual(tally);
  });
  it("a played day stays within the bound", async () => {
    const { mcp, sess } = await start(13, "sh-day");
    const days = new Map<number, Record<string, number>>();
    for (let i = 0; i < 432; i++) {
      await mcp.callTool("noteMessage", { messageId: `d${i}`, worldFirst: true });
      sess.settleWorld({ messageId: `d${i}`, worldFirst: true });
      if (sess.moveDay) days.set(sess.moveDay.day, { ...sess.moveDay.byCategory });
      if (i % 24 === 23) { const adv = (await mcp.callTool("advanceGame", {})) as any; if (adv?.held) await endHeldNight((n, a) => mcp.callTool(n, a), "r-sh", undefined, { stopWhenDue: true }); }
    }
    const busiest = [...days.values()].sort((a, b) => Object.values(b).reduce((x, y) => x + y, 0) - Object.values(a).reduce((x, y) => x + y, 0))[0]!;
    const n = (busiest.scheme ?? 0) + (busiest.scarcity ?? 0) + (busiest["routine-personality"] ?? 0);
    expect(n).toBeGreaterThan(MOVE_SHARE_MIN_SAMPLE);
    // waiting and approach moves are recorded after the check, so a point of slack
    for (const [c, max] of Object.entries(MOVE_SHARE_BOUNDS)) expect((busiest[c] ?? 0) / n).toBeLessThanOrEqual(max + 0.05);
  }, 600_000);
});
