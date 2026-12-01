import { describe, it, expect } from "vitest";
import { GameSessionRegistry } from "../../src/composition/registry";
import { composeRuntime } from "../../src/composition/runtime";
import { FakeClock } from "../../src/adapters/time/FakeClock";

/**
 * World first, slice S1 (ORW-1247 / TC-2.1): `settleWorld` freezes a snapshot, `turnFacts` returns exactly it, and while it is frozen an ENGINE-initiated move into or out of the player's room is deferred (never dropped)
 * and applied by the next `settleWorld`. A whole-house event that also seats the player is a scene change, applied at once.
 */
async function start(seed: number, user: string) {
  const reg = composeRuntime({ clock: new FakeClock(), seed }).registry as GameSessionRegistry;
  const mcp = reg.resolver()("player", user);
  await mcp.callTool("createCharacter", { playerName: "The Player", seed, archetype: "floater" });
  const sess = reg.sandboxFor(user).session as any;
  return { mcp, sess };
}
const cause = { category: "show-pacing", source: "test" } as const;
const roomOf = (sess: any, id: string) => sess.presence.get(id);
const exportOf = (sess: any) => JSON.stringify(sess.snapshot());

/** Opens a world-first turn and settles it; returns the player's room, an NPC standing there and one standing elsewhere (moved there if need be). */
async function settled(seed: number, user: string, msg = "m1") {
  const { mcp, sess } = await start(seed, user);
  await mcp.callTool("noteMessage", { messageId: "warm" }); // the first message starts the clock
  await mcp.callTool("noteMessage", { messageId: msg, worldFirst: true });
  const me = sess.house.player.id as string;
  const npcs = sess.house.npcs.map((n: any) => n.id as string);
  const view = sess.settleWorld({ messageId: msg, worldFirst: true });
  return { mcp, sess, me, npcs, view };
}

/** A nominations ceremony as the live scene (staged in the living room), with no competition, circle or pending card in the way. */
function openCeremony(sess: any): void {
  sess.live.pending = undefined; sess.live.competition = undefined; sess.live.ceremony = undefined; sess.live.champagneCircle = undefined; sess.live.finished = false;
  sess.ceremonyBeat = "nominations"; sess.ceremonyHeld = null;
}

describe("settleWorld / turnFacts", () => {
  it("freezes a snapshot; turnFacts returns exactly what settleWorld froze; a retried id changes nothing", async () => {
    const { sess, view } = await settled(21, "s1-a");
    expect(view.snapshotId).toMatch(/^\d+:m1$/);
    expect(view.minutes).toBeGreaterThan(0);
    expect(view.deferredApplied).toBe(0);
    const facts = sess.turnFacts({ snapshotId: view.snapshotId });
    expect(facts.snapshotId).toBe(view.snapshotId);
    expect(facts.room).toBe(sess.presence.get(sess.house.player.id));
    const before = exportOf(sess);
    const again = sess.settleWorld({ messageId: "m1", worldFirst: true });
    expect(again).toEqual(view);
    expect(exportOf(sess)).toBe(before);
    expect(sess.turnFacts({ snapshotId: view.snapshotId })).toEqual(facts);
    expect(sess.turnFacts({ snapshotId: "0:nope" })).toBeNull();
  });

  it("does nothing without the per-turn opt-in", async () => {
    const { mcp, sess } = await start(22, "s1-b");
    await mcp.callTool("noteMessage", { messageId: "m1" });
    const before = exportOf(sess);
    const v = sess.settleWorld({ messageId: "m1", worldFirst: true });
    expect(v.snapshotId).toBe("");
    expect(sess.turnFacts({ snapshotId: v.snapshotId })).toBeNull();
    expect(exportOf(sess)).toBe(before);
  });

  it("keeps the last two snapshots only", async () => {
    const { mcp, sess } = await start(23, "s1-c");
    const ids: string[] = [];
    for (const m of ["a", "b", "c"]) { await mcp.callTool("noteMessage", { messageId: m, worldFirst: true }); ids.push(sess.settleWorld({ messageId: m, worldFirst: true }).snapshotId); }
    expect(sess.turnFacts({ snapshotId: ids[0]! })).toBeNull();
    expect(sess.turnFacts({ snapshotId: ids[1]! })).not.toBeNull();
    expect(sess.turnFacts({ snapshotId: ids[2]! })).not.toBeNull();
  });
});

describe("the deferred room", () => {
  it("before any freeze an engine move applies at once", async () => {
    const { mcp, sess } = await start(31, "s1-d");
    await mcp.callTool("noteMessage", { messageId: "m1", worldFirst: true });
    const [a] = sess.house.npcs.map((n: any) => n.id);
    const to = roomOf(sess, a) === "kitchen" ? "bedroom-a" : "kitchen";
    expect(sess.engineMoveNpc(a, to, cause)).toBe(true);
    expect(roomOf(sess, a)).toBe(to);
  });

  it("after the freeze a move into the player's room waits, and the next settleWorld applies it as an arrival", async () => {
    const { mcp, sess, me, npcs, view } = await settled(32, "s1-e");
    const pr = roomOf(sess, me);
    const other = pr === "kitchen" ? "backyard" : "kitchen";
    const w = npcs[0]!;
    sess.engineMoveNpc(w, other, cause); // standing elsewhere (neither end is the player's room)
    expect(roomOf(sess, w)).toBe(other);
    expect(sess.engineMoveNpc(w, pr, cause)).toBe(false);
    expect(roomOf(sess, w)).toBe(other);
    expect(sess.deferredRoomMoves.length).toBe(1);
    await mcp.callTool("noteMessage", { messageId: "m2", worldFirst: true });
    const v2 = sess.settleWorld({ messageId: "m2", worldFirst: true });
    expect(v2.deferredApplied).toBe(1);
    expect(roomOf(sess, w)).toBe(pr);
    expect(sess.deferredRoomMoves.length).toBe(0);
    const facts = sess.turnFacts({ snapshotId: v2.snapshotId });
    expect(facts.mustVoice).toContainEqual({ id: w, kind: "arrival" });
    expect(view.snapshotId).not.toBe(v2.snapshotId);
  });

  it("a move out of the player's room waits and comes back as a departure", async () => {
    const { mcp, sess, me, npcs } = await settled(33, "s1-f");
    const pr = roomOf(sess, me);
    const w = npcs[0]!;
    sess.presence.set(w, pr); // standing with the player
    const other = pr === "kitchen" ? "backyard" : "kitchen";
    expect(sess.engineMoveNpc(w, other, cause)).toBe(false);
    expect(roomOf(sess, w)).toBe(pr);
    await mcp.callTool("noteMessage", { messageId: "m2", worldFirst: true });
    sess.settleWorld({ messageId: "m2", worldFirst: true });
    expect(roomOf(sess, w)).toBe(other);
    const facts = sess.turnFacts({ snapshotId: `${sess.beatSeq}:m2` }) ?? [...sess.facts].pop();
    expect(facts.mustVoice).toContainEqual({ id: w, kind: "departure" });
  });

  it("a later move of the same houseguest supersedes the waiting one (logged, not dropped silently)", async () => {
    const { sess, me, npcs } = await settled(34, "s1-g");
    const pr = roomOf(sess, me);
    const w = npcs[0]!;
    const other = pr === "kitchen" ? "backyard" : "kitchen";
    sess.engineMoveNpc(w, other, cause);
    expect(sess.engineMoveNpc(w, pr, cause)).toBe(false);
    const third = ["kitchen", "backyard", "bathroom", "bedroom-a"].find((r) => r !== pr && r !== other)!;
    expect(sess.engineMoveNpc(w, third, cause)).toBe(true); // neither end is the player's room: applies at once
    expect(roomOf(sess, w)).toBe(third);
    expect(sess.deferredRoomMoves.length).toBe(0);
  });

  it("TC-2.1 crit 3: a ceremony gather asked for after the snapshot leaves the player's room unchanged; the next settle applies it", async () => {
    const { mcp, sess, me, npcs } = await settled(35, "s1-h");
    sess.presence.set(me, "living-room"); // the player already stands in the ceremony's room: they are not moved by it
    sess.presenceBase?.set(me, "living-room");
    for (const id of npcs) sess.presence.set(id, "kitchen");
    const here = (): string[] => npcs.filter((id: string) => roomOf(sess, id) === "living-room");
    openCeremony(sess);
    sess.gatherForCeremony(true);
    expect(here()).toEqual([]);
    expect(sess.deferredRoomMoves.length).toBeGreaterThan(0);
    await mcp.callTool("noteMessage", { messageId: "m2", worldFirst: true });
    const v = sess.settleWorld({ messageId: "m2", worldFirst: true });
    expect(v.deferredApplied).toBeGreaterThan(0);
    expect(here().length).toBeGreaterThanOrEqual(v.deferredApplied); // the tick the next message steps may seat others too
    expect(sess.turnFacts({ snapshotId: v.snapshotId }).mustVoice.filter((m: any) => m.kind === "arrival").length).toBe(v.deferredApplied);
  });

  it("a whole-house event that also seats the player is applied at once and handed over as a production item", async () => {
    const { mcp, sess, me, npcs } = await settled(36, "s1-i");
    sess.presence.set(me, "kitchen");
    sess.presenceBase?.set(me, "kitchen");
    for (const id of npcs) sess.presence.set(id, "backyard");
    openCeremony(sess);
    sess.gatherForCeremony(true);
    expect(roomOf(sess, me)).toBe("living-room");
    expect(npcs.every((id: string) => roomOf(sess, id) === "living-room")).toBe(true);
    expect(sess.deferredRoomMoves.length).toBe(0);
    await mcp.callTool("noteMessage", { messageId: "m2", worldFirst: true });
    const v = sess.settleWorld({ messageId: "m2", worldFirst: true });
    expect(v.deferredApplied).toBe(0);
    const facts = sess.turnFacts({ snapshotId: v.snapshotId });
    const prod = facts.mustVoice.filter((m: any) => m.kind === "production").map((m: any) => m.id).sort();
    expect(prod).toEqual([...npcs].sort());
  });

  it("property: over 500 random sequences a deferred move is never dropped (applied by the next settle or superseded by a later move of that houseguest)", async () => {
    const { mcp, sess, me, npcs } = await settled(37, "s1-j");
    const rooms = ["kitchen", "backyard", "living-room", "bathroom", "bedroom-a", "bedroom-b"];
    let seedN = 12345;
    const rnd = (n: number) => { seedN = (seedN * 1103515245 + 12345) & 0x7fffffff; return seedN % n; };
    let msg = 1;
    const wanted = new Map<string, string>(); // id -> the room of its latest deferred move, cleared when superseded
    for (let i = 0; i < 500; i++) {
      const steps = 1 + rnd(6);
      for (let k = 0; k < steps; k++) {
        const op = rnd(10);
        if (op === 0) { sess.presence.set(me, rooms[rnd(rooms.length)]!); continue; }
        const id = npcs[rnd(npcs.length)]!;
        const to = rooms[rnd(rooms.length)]!;
        const applied = sess.engineMoveNpc(id, to, cause);
        if (applied) { wanted.delete(id); expect(roomOf(sess, id)).toBe(to); }
        else if (roomOf(sess, id) !== to) wanted.set(id, to);
      }
      const pending = new Map<string, string>((sess.deferredRoomMoves as any[]).map((d) => [d.id, d.to]));
      expect([...pending].sort()).toEqual([...wanted].sort()); // the queue is exactly the latest unsuperseded deferred moves
      msg++;
      await mcp.callTool("noteMessage", { messageId: `p${msg}`, worldFirst: true });
      sess.settleWorld({ messageId: `p${msg}`, worldFirst: true });
      expect(sess.deferredRoomMoves.length).toBe(0);
      for (const [id, to] of wanted) expect(roomOf(sess, id)).toBe(to);
      wanted.clear();
    }
  });
});
