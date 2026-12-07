import { describe, it, expect } from "vitest";
import { GameSessionRegistry } from "../../src/composition/registry";
import { composeRuntime } from "../../src/composition/runtime";
import { FakeClock } from "../../src/adapters/time/FakeClock";
import { SeededRandom } from "../../src/adapters/random/SeededRandom";
import { buildWorldBlock, renderWorldBlock } from "../../src/engine/worldBlock";
import { HELD_VOICINGS, allowedHeldVoicing, chooseHeldVoicing, heldUrgency, heldVoicingSheet, type HeldVoicing } from "../../src/engine/heldVoicing";

/** ORW-1519: a held approach or a held answer to the player's call shows in the houseguest's own manner: silence, a hint, or telling the player. */
const share = (sheet: ReturnType<typeof heldVoicingSheet>): Record<HeldVoicing, number> => {
  const rng = new SeededRandom(1519);
  const n = { silent: 0, hint: 0, outright: 0 };
  for (let i = 0; i < 3000; i++) n[chooseHeldVoicing(sheet, rng.next())]++;
  return { silent: n.silent / 3000, hint: n.hint / 3000, outright: n.outright / 3000 };
};

describe("ORW-1519: the manner follows the person and the urgency", () => {
  const calm = heldUrgency({ called: false, asked: false, privateWord: false, onTheBlock: false });
  const pressing = heldUrgency({ called: false, asked: false, privateWord: true, onTheBlock: true });

  it("a blunt close one tells the player more than a guarded distant one, and every manner stays possible", () => {
    const blunt = share(heldVoicingSheet({ archetype: "hothead", strategyStyle: "emotional", closeness: 0.9, urgency: calm }));
    const guarded = share(heldVoicingSheet({ archetype: "mastermind", strategyStyle: "under-the-radar", closeness: 0.2, urgency: calm }));
    expect(blunt.outright).toBeGreaterThan(guarded.outright + 0.2);
    expect(guarded.silent + guarded.hint).toBeGreaterThan(blunt.silent + blunt.hint);
    for (const k of HELD_VOICINGS) { expect(blunt[k]).toBeGreaterThan(0); expect(guarded[k]).toBeGreaterThan(0); }
  });

  it("urgency makes silence rarer and telling more common, for the same person", () => {
    const who = { archetype: "analyst", strategyStyle: "strategic", closeness: 0.4 };
    const a = share(heldVoicingSheet({ ...who, urgency: calm }));
    const b = share(heldVoicingSheet({ ...who, urgency: pressing }));
    expect(b.silent).toBeLessThan(a.silent);
    expect(b.outright).toBeGreaterThan(a.outright);
  });

  it("the house bounds it: a hint must be seen; nothing is told from out of reach or into a private talk", () => {
    const at = { awake: true, here: true, playerReachable: true, visible: true, adjacent: true, privateTalk: false };
    expect(allowedHeldVoicing("outright", at)).toBe("outright");
    expect(allowedHeldVoicing("outright", { ...at, visible: false })).toBe("outright");
    expect(allowedHeldVoicing("hint", { ...at, visible: false })).toBe("silent");
    expect(allowedHeldVoicing("outright", { ...at, privateTalk: true })).toBe("hint");
    expect(allowedHeldVoicing("outright", { ...at, visible: false, adjacent: false })).toBe("silent");
    for (const k of ["awake", "here", "playerReachable"] as const) expect(allowedHeldVoicing("outright", { ...at, [k]: false })).toBe("silent");
  });

  it("the block hands the narrator a manner, never a number, a reason or a room", () => {
    const text = renderWorldBlock(buildWorldBlock({ snapshotId: "s:1", room: "living-room", roomName: "the living room", here: [], asleep: [], moves: [], held: [{ name: "A", voicing: "hint" }, { name: "B", voicing: "outright", called: true }, { name: "C", voicing: "silent", called: true }] }));
    const lines = text.split("\n").filter((l) => l.startsWith("Held up"));
    expect(lines).toHaveLength(3);
    expect(lines[0]).toContain("something the player can notice");
    expect(lines[1]).toContain("B, whom you called, cannot come yet");
    expect(lines[2]).toContain("sends no word");
    expect(lines.join(" ")).not.toMatch(/\d|asleep|bedroom|kitchen/);
  });
});

async function start(seed: number, user: string) {
  const rt = composeRuntime({ clock: new FakeClock(), seed });
  const reg = rt.registry as GameSessionRegistry;
  const mcp = reg.resolver()("player", user);
  await mcp.callTool("createCharacter", { playerName: "The Player", seed, archetype: "floater" });
  const sess = reg.sandboxFor(user).session as any;
  sess.setMinuteMapEnabled(true);
  const door = sess.engineMoveNpc.bind(sess);
  sess.engineMoveNpc = (id: string, room: string, cause: { source: string }, ...rest: unknown[]) => (cause.source === "plan-walk" ? false : door(id, room, cause, ...rest));
  sess.presenceStepForMinutes = () => []; // these cases place people by hand
  await mcp.callTool("noteMessage", { messageId: "warm" });
  await mcp.callTool("noteMessage", { messageId: "m1", worldFirst: true });
  sess.live.premiereEntrance = undefined; sess.live.champagneCircle = undefined; sess.live.pending = undefined; sess.live.competition = undefined; sess.live.ceremony = undefined; sess.ceremonyBeat = null; sess.ceremonyHeld = null;
  const me = sess.house.player.id as string;
  const w = sess.house.npcs[0].id as string;
  sess.awakeNow = () => new Set(sess.house.npcs.map((n: any) => n.id as string));
  sess.presence.set(me, "living-room");
  sess.presence.set(w, "kitchen"); // in view of the living room
  sess.settleWorld({ messageId: "m1", worldFirst: true });
  const next = async (m: string) => { await mcp.callTool("noteMessage", { messageId: m, worldFirst: true }); return sess.settleWorld({ messageId: m, worldFirst: true }); };
  const block = async (v: { snapshotId: string }) => ((await mcp.callTool("getMomentPrompt", { worldFirst: true, snapshotId: v.snapshotId })) as any).worldBlock as string;
  const heldLines = async (v: { snapshotId: string }) => (await block(v)).split("\n").filter((l) => l.startsWith("Held up"));
  return { mcp, sess, me, w, next, block, heldLines };
}
const approach = { category: "summoned", source: "approach" } as const;

describe("ORW-1519: in the live settle", () => {
  it("a held approach that wants to be noticed is told once, and still arrives later", async () => {
    const t = await start(32, "h1");
    t.sess.heldVoicingFor = () => "hint";
    t.sess.engineMoveNpc(t.w, "living-room", approach);
    const real = t.sess.holdsForRoomRate.bind(t.sess);
    t.sess.holdsForRoomRate = () => true;
    const first = await t.next("m2");
    expect(await t.heldLines(first)).toEqual([expect.stringContaining(`${t.sess.nameOf(t.w)} wants the player`)]);
    expect(await t.heldLines(await t.next("m3"))).toEqual([]);
    t.sess.holdsForRoomRate = real;
    await t.next("m4");
    expect(t.sess.presence.get(t.w)).toBe("living-room");
  });

  it("a silent held approach adds nothing to the block", async () => {
    const t = await start(32, "h2");
    t.sess.heldVoicingFor = () => "silent";
    t.sess.engineMoveNpc(t.w, "living-room", approach);
    t.sess.holdsForRoomRate = () => true;
    expect(await t.heldLines(await t.next("m2"))).toEqual([]);
  });

  it("a promised call held up by a talk is not retracted: it is voiced, protected, and arrives late", async () => {
    const t = await start(32, "h3");
    t.sess.heldVoicingFor = () => "outright";
    await t.mcp.callTool("noteMessage", { messageId: "m2", worldFirst: true });
    t.sess.summonPending = [{ id: t.w, messageId: "m2", due: "this", turn: t.sess.playerTurnNo }];
    t.sess.summonAnswers = [{ messageId: "m2", id: t.w, outcome: { outcome: "comes", cue: "comes over when you call" } }];
    const tethered = t.sess.tetheredIds.bind(t.sess);
    t.sess.tetheredIds = () => new Set([t.w]);
    const text = await t.block(t.sess.settleWorld({ messageId: "m2", worldFirst: true }));
    expect(text).toContain(`${t.sess.nameOf(t.w)}, whom you called, cannot come yet`);
    expect(text).not.toContain("Your call:");
    expect(text).not.toContain("does not come after all");
    expect(t.sess.engineMoveNpc(t.w, "bathroom", { category: "routine-personality", source: "walk-out" })).toBe(false);
    t.sess.tetheredIds = tethered;
    await t.next("m3");
    expect(t.sess.presence.get(t.w)).toBe("living-room");
  });

  it("a held call that never clears is retracted at the bound", async () => {
    const t = await start(32, "h4");
    t.sess.pushDeferred({ id: t.w, to: "living-room", cause: { category: "summoned", source: "summon" }, queuedAt: "m1", from: "kitchen", promised: true });
    t.sess.tetheredIds = () => new Set([t.w]);
    for (const m of ["m2", "m3", "m4"]) await t.next(m);
    expect(t.sess.summonAnswerFor("m4")).toBeNull();
    await t.next("m5");
    expect(t.sess.summonAnswerFor("m5")?.cue).toBe("does not come after all");
    expect(t.sess.deferredMoveStats()).toMatchObject({ expired: 1, pending: 0 });
  });

  it("the chosen manner is seeded (the same game picks the same) and is saved with the held move", async () => {
    const pick = async (user: string) => {
      const t = await start(32, user);
      t.sess.engineMoveNpc(t.w, "living-room", approach);
      t.sess.holdsForRoomRate = () => true;
      await t.next("m2");
      return { voice: t.sess.deferredRoomMoves[0].voice as HeldVoicing, saved: t.sess.snapshot().worldFirst.deferredRoomMoves[0].voice as HeldVoicing };
    };
    const a = await pick("h5a");
    expect(HELD_VOICINGS).toContain(a.voice);
    expect(a.saved).toBe(a.voice);
    expect((await pick("h5b")).voice).toBe(a.voice);
  });
});
