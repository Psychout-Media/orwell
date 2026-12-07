import { describe, it, expect } from "vitest";
import { mkdtempSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { FileSaveStore } from "../../src/adapters/engine/FileSaveStore";
import { GameSessionRegistry } from "../../src/composition/registry";
import { composeRuntime } from "../../src/composition/runtime";
import { FakeClock } from "../../src/adapters/time/FakeClock";

/** ORW-1518: the deferred-move ledger survives a restart; an approach is held as a plain late arrival (its question withdrawn); a promised summons whose houseguest turned in is never retried (ORW-1519 holds the other conflicts). */
async function start(seed: number, user: string, dir?: string) {
  const rt = composeRuntime({ clock: new FakeClock(), seed, ...(dir ? { saveStore: new FileSaveStore(dir) } : {}) });
  const reg = rt.registry as GameSessionRegistry;
  const mcp = reg.resolver()("player", user);
  await mcp.callTool("createCharacter", { playerName: "The Player", seed, archetype: "floater" });
  const sess = reg.sandboxFor(user).session as any;
  sess.setMinuteMapEnabled(true);
  // These cases count their own moves: the off-screen tick's planned walks (ORW-1444 holds them through the same door; worldFirstPlanWalks1444 covers them) are kept out of the ledger here.
  const door = sess.engineMoveNpc.bind(sess);
  sess.engineMoveNpc = (id: string, room: string, cause: { source: string }, ...rest: unknown[]) => (cause.source === "plan-walk" ? false : door(id, room, cause, ...rest));
  await mcp.callTool("noteMessage", { messageId: "warm" });
  await mcp.callTool("noteMessage", { messageId: "m1", worldFirst: true });
  sess.live.premiereEntrance = undefined; sess.live.champagneCircle = undefined; sess.live.pending = undefined; sess.live.competition = undefined; sess.live.ceremony = undefined; sess.ceremonyBeat = null; sess.ceremonyHeld = null;
  for (const [id, room] of sess.presenceBase ?? []) if (sess.presence.has(id)) sess.presence.set(id, room);
  const me = sess.house.player.id as string;
  const pr = sess.presence.get(me);
  const w = sess.house.npcs.map((n: any) => n.id as string).find((id: string) => sess.presence.get(id) !== pr)!;
  sess.settleWorld({ messageId: "m1", worldFirst: true });
  return { rt, reg, mcp, sess, me, pr, w };
}
const next = async (mcp: any, sess: any, n: number) => { await mcp.callTool("noteMessage", { messageId: `m${n}`, worldFirst: true }); return sess.settleWorld({ messageId: `m${n}`, worldFirst: true }); };
const asleep = (sess: any, id: string) => { const real = sess.awakeNow.bind(sess); sess.awakeNow = () => { const a = real(); const s = new Set<string>(a ?? sess.presenceActive()); s.delete(id); return s; }; return () => { sess.awakeNow = real; }; };
const walkIn = { category: "routine-personality", source: "walk-in" } as const;
const approach = { category: "summoned", source: "approach" } as const;

describe("ORW-1518: the ledger persists", () => {
  it("counts survive a save and reload; a game that never held a move writes no key", async () => {
    const dir = mkdtempSync(join(tmpdir(), "orwell-1518-"));
    const a = await start(32, "p1", dir);
    expect(a.sess.snapshot().worldFirst?.deferredLedger).toBeUndefined();
    a.sess.engineMoveNpc(a.w, a.pr, walkIn);
    asleep(a.sess, a.w);
    await next(a.mcp, a.sess, 2);
    const before = a.sess.deferredMoveStats();
    expect(before).toMatchObject({ queued: 1, retried: 1 });
    expect(a.sess.snapshot().worldFirst.deferredLedger).toMatchObject({ queued: 1, retried: 1 });
    const fresh = await start(32, "p1b");
    fresh.sess.restore(JSON.parse(JSON.stringify(a.sess.snapshot())));
    expect(fresh.sess.deferredMoveStats()).toEqual(before);
    // an older save (no key) loads as the zero ledger
    const old = JSON.parse(JSON.stringify(a.sess.snapshot())); delete old.worldFirst.deferredLedger;
    fresh.sess.restore(old);
    expect(fresh.sess.deferredMoveStats()).toMatchObject({ queued: 0, retried: 0, fired: 0, dropped: 0, expired: 0 });
    // a malformed key is tolerated
    const bad = JSON.parse(JSON.stringify(a.sess.snapshot())); bad.worldFirst.deferredLedger = { queued: "x", droppedByReason: { a: -1, b: 2 } };
    fresh.sess.restore(bad);
    expect(fresh.sess.deferredMoveStats()).toMatchObject({ queued: 0, droppedByReason: { b: 2 } });
  });

  it("the saved ledger carries no name or room", async () => {
    const { sess, w, pr, me } = await start(32, "p2");
    sess.engineMoveNpc(w, pr, walkIn);
    const json = JSON.stringify(sess.snapshot().worldFirst.deferredLedger);
    expect(json).not.toContain(w); expect(json).not.toContain(me); expect(json).not.toContain(String(pr));
  });

  it("the boundary: health and the player-facing world view carry only the counts", async () => {
    const { rt, mcp, sess, w, pr } = await start(32, "p3");
    sess.engineMoveNpc(w, pr, walkIn);
    const health = JSON.stringify((rt as any).orchestrator.sandboxHealth("p3").deferredMoves);
    expect(health).not.toContain(w); expect(health).not.toContain(String(pr));
    const v = await next(mcp, sess, 2);
    expect(JSON.stringify(v)).not.toContain("deferredLedger");
  });
});

describe("ORW-1518: approach and promised summons", () => {
  it("a held approach has its question withdrawn at once and arrives late as a plain arrival", async () => {
    const { mcp, sess, w, pr } = await start(32, "a1");
    sess.live.approachAsked = { [w]: { q: "q", week: 1, n: 1, shownAt: 0 } };
    sess.live.interruption = { npc: w };
    expect(sess.engineMoveNpc(w, pr, approach)).toBe(false);
    const orig = sess.presence.get(w);
    const wake = asleep(sess, w);
    await next(mcp, sess, 2);
    expect(sess.deferredRoomMoves.length).toBe(1);
    expect(sess.deferredRoomMoves[0].late).toBe(true);
    expect(sess.live.approachAsked[w].withdrawn).toBe(true);
    expect(sess.live.interruption).toBeUndefined();
    expect(sess.deferredMoveStats()).toMatchObject({ retried: 1, dropped: 0 });
    await mcp.callTool("noteMessage", { messageId: "m3", worldFirst: true });
    sess.presence.set(w, orig); wake();
    sess.settleWorld({ messageId: "m3", worldFirst: true });
    expect(sess.presence.get(w)).toBe(pr);
    expect(sess.live.approachAsked[w].withdrawn).toBe(true); // the late arrival does not bring the question back
    expect(sess.deferredMoveStats()).toMatchObject({ fired: 1, pending: 0 });
  });

  it("an approach whose rule never passes expires after the bound", async () => {
    const { mcp, sess, w, pr } = await start(32, "a2");
    sess.engineMoveNpc(w, pr, approach);
    asleep(sess, w);
    for (let i = 2; i <= 7; i++) await next(mcp, sess, i);
    expect(sess.deferredMoveStats()).toMatchObject({ expired: 1, retried: 3, fired: 0, pending: 0 });
  });

  it("a held late approach is saved with its flag and age", async () => {
    const { mcp, sess, w, pr } = await start(32, "a3");
    sess.engineMoveNpc(w, pr, approach);
    asleep(sess, w);
    await next(mcp, sess, 2);
    const snap = JSON.parse(JSON.stringify(sess.snapshot()));
    expect(snap.worldFirst.deferredRoomMoves[0]).toMatchObject({ late: true, age: 1 });
  });

  it("a promised summons whose houseguest turned in is not retried: the failure retracts it and it never arrives later", async () => {
    const { mcp, sess, w, pr } = await start(32, "s1");
    const orig = sess.presence.get(w);
    sess.deferredRoomMoves = [];
    sess.pushDeferred({ id: w, to: pr, cause: { category: "summoned", source: "summon" }, queuedAt: "m1", from: orig, promised: true });
    const wake = asleep(sess, w);
    await next(mcp, sess, 2);
    expect(sess.deferredRoomMoves.length).toBe(0);
    expect(sess.deferredMoveStats()).toMatchObject({ retried: 0, dropped: 1, droppedByReason: { asleep: 1 } });
    expect(sess.summonAnswers.some((a: any) => a.id === w && a.outcome.outcome === "not-coming")).toBe(true);
    wake();
    await next(mcp, sess, 3);
    expect(sess.presence.get(w)).not.toBe(pr);
  });
});
