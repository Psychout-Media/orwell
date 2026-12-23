import { describe, it, expect } from "vitest";
import { GameSessionRegistry } from "../../src/composition/registry";
import { composeRuntime } from "../../src/composition/runtime";
import { FakeClock } from "../../src/adapters/time/FakeClock";
import { buildWorldBlock, renderWorldBlock } from "../../src/engine/worldBlock";

/** ORW-1421 (resiliency plan 3.10, ruling a): a move that loses a conflict is deferred, not dropped. */
async function start(seed: number, user: string) {
  const rt = composeRuntime({ clock: new FakeClock(), seed });
  const reg = rt.registry as GameSessionRegistry;
  const mcp = reg.resolver()("player", user);
  await mcp.callTool("createCharacter", { playerName: "The Player", seed, archetype: "floater" });
  const sess = reg.sandboxFor(user).session as any;
  sess.setMinuteMapEnabled(true);
  // These cases count ONE move of their own: the off-screen tick's planned walks (ORW-1444 holds them through the same door; worldFirstPlanWalks1444 covers them) are kept out of the ledger here.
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
const walkIn = { category: "routine-personality", source: "walk-in" } as const;
const asleep = (sess: any, id: string) => { const real = sess.awakeNow.bind(sess); sess.awakeNow = () => { const a = real(); const s = new Set<string>(a ?? sess.presenceActive()); s.delete(id); return s; }; return () => { sess.awakeNow = real; }; };

describe("ORW-1421: deferred moves are held and retried", () => {
  it("a move that loses a rule is held, then fires once the rule passes, and the wait is counted", async () => {
    const { mcp, sess, w, pr } = await start(32, "d1");
    expect(sess.engineMoveNpc(w, pr, walkIn)).toBe(false);
    const orig = sess.presence.get(w);
    const wake = asleep(sess, w);
    await next(mcp, sess, 2);
    expect(sess.presence.get(w)).not.toBe(pr);
    expect(sess.deferredRoomMoves.length).toBe(1);
    expect(sess.deferredMoveStats()).toMatchObject({ queued: 1, retried: 1, fired: 0, dropped: 0, pending: 1 });
    await mcp.callTool("noteMessage", { messageId: "m3", worldFirst: true });
    sess.presence.set(w, orig); // a sleeper does not wander; the test stubs only the awake set
    wake();
    sess.settleWorld({ messageId: "m3", worldFirst: true });
    expect(sess.presence.get(w)).toBe(pr);
    expect(sess.deferredMoveStats()).toMatchObject({ queued: 1, fired: 1, pending: 0 });
  });

  it("a move whose rule never passes expires after the bound, and is counted as expired", async () => {
    const { mcp, sess, w, pr } = await start(32, "d2");
    sess.engineMoveNpc(w, pr, walkIn);
    asleep(sess, w);
    for (let i = 2; i <= 7; i++) await next(mcp, sess, i);
    expect(sess.deferredRoomMoves.length).toBe(0);
    expect(sess.presence.get(w)).not.toBe(pr);
    expect(sess.deferredMoveStats()).toMatchObject({ expired: 1, fired: 0, pending: 0, retried: 3 });
  });

  it("a stale reason (moved since) is a real drop, never retried", async () => {
    const { mcp, sess, w, pr } = await start(32, "d3");
    sess.engineMoveNpc(w, pr, walkIn);
    const from = sess.presence.get(w);
    sess.presence.set(w, from === "kitchen" ? "bedroom" : "kitchen");
    await next(mcp, sess, 2);
    expect(sess.deferredMoveStats()).toMatchObject({ dropped: 1, retried: 0, droppedByReason: { "moved-since": 1 } });
  });

  it("a pending story move is voiced as pending, never as done, and the ledger leaks no names or rooms", async () => {
    const { rt, sess, w, pr } = await start(32, "d4");
    const text = renderWorldBlock(buildWorldBlock({ snapshotId: "s:1", room: "living-room", roomName: "the living room", here: [], asleep: [], moves: [], pending: [{ name: "A", dir: "coming" }, { name: "B", dir: "leaving" }] } as any));
    expect(text).toContain("Not yet happened (pending; do NOT narrate as done");
    expect(text).toContain("A on the way in");
    expect(text).toContain("B about to step out");
    sess.engineMoveNpc(w, pr, walkIn);
    const health = (rt as any).orchestrator.sandboxHealth("d4");
    expect(health.deferredMoves).toMatchObject({ queued: 1, pending: 1 });
    const stats = JSON.stringify([sess.deferredMoveStats(), health?.deferredMoves ?? null]);
    expect(stats).not.toContain(w);
    expect(stats).not.toContain(String(pr));
  });

  it("zero presence mismatches over a run of settles", async () => {
    const { mcp, sess, w, pr } = await start(32, "d5");
    sess.engineMoveNpc(w, pr, walkIn);
    for (let i = 2; i <= 5; i++) await next(mcp, sess, i);
    expect(sess.deferredMoveStats().presenceMismatches).toBe(0);
  });
  it("a houseguest the show calls away from the player's room is a departure, never a presence mismatch (the diary-room overlay leaves the occupancy record where it was)", async () => {
    const { mcp, sess, w, pr } = await start(32, "d6");
    await next(mcp, sess, 2);
    sess.presence.set(w, pr); sess.shownRoom = pr; sess.shownHere = new Set<string>([w]);   // w is in the picture the player was last shown
    const real = sess.notInHouseNow.bind(sess);
    sess.notInHouseNow = () => new Set<string>([...(real() ?? []), w]);   // production calls w to the Diary Room: an overlay on the record, not a move of it
    await next(mcp, sess, 3);
    expect(sess.presence.get(w)).toBe(pr);                                // the record keeps the room, by design
    expect(sess.deferredMoveStats().presenceMismatches).toBe(0);
  });
});
