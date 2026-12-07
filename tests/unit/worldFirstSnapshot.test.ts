import { describe as describe0, it, expect, beforeEach } from "vitest";
import { GameSessionRegistry } from "../../src/composition/registry";
import { composeRuntime } from "../../src/composition/runtime";
import { FakeClock } from "../../src/adapters/time/FakeClock";

/** S4: every test of this file runs twice, with the minute map off (the old per-tick re-seat) and on (production's setting). `MODE` is read by `start`. */
let MODE = false;
const describe = (name: string, f: () => void): void => { for (const mode of [false, true]) describe0(`${name} [minute map ${mode ? "on" : "off"}]`, () => { beforeEach(() => { MODE = mode; }); f(); }); };

/**
 * World first, slice S1 (ORW-1247 / TC-2.1): `settleWorld` freezes a snapshot, `turnFacts` returns exactly it, and while it is frozen an ENGINE-initiated move into or out of the player's room is deferred (never dropped)
 * and applied by the next `settleWorld`. A whole-house event that also seats the player is a scene change, applied at once.
 */
async function start(seed: number, user: string) {
  const reg = composeRuntime({ clock: new FakeClock(), seed }).registry as GameSessionRegistry;
  const mcp = reg.resolver()("player", user);
  await mcp.callTool("createCharacter", { playerName: "The Player", seed, archetype: "floater" });
  const sess = reg.sandboxFor(user).session as any;
  sess.setMinuteMapEnabled(MODE); // S4: the file runs in both modes: the old per-tick re-seat (off) and the minute map (on)
  return { mcp, sess };
}
const cause = { category: "show-pacing", source: "test" } as const;
const roomOf = (sess: any, id: string) => sess.presence.get(id);
const exportOf = (sess: any) => JSON.stringify(sess.snapshot());

/** Opens a world-first turn and settles it; returns the player's room, an NPC standing there and one standing elsewhere (moved there if need be). */
async function settled(seed: number, user: string, msg = "m1", prep?: (sess: any, me: string, npcs: string[]) => void) {
  const { mcp, sess } = await start(seed, user);
  await mcp.callTool("noteMessage", { messageId: "warm" }); // the first message starts the clock
  await mcp.callTool("noteMessage", { messageId: msg, worldFirst: true });
  const me = sess.house.player.id as string;
  const npcs = sess.house.npcs.map((n: any) => n.id as string);
  calm(sess);
  prep?.(sess, me, npcs); // arrange the house BEFORE the freeze, so the snapshot holds it
  const view = sess.settleWorld({ messageId: msg, worldFirst: true });
  return { mcp, sess, me, npcs, view };
}

/** A nominations ceremony as the live scene (staged in the living room), with no competition, circle or pending card in the way. */
function openCeremony(sess: any): void {
  sess.live.pending = undefined; sess.live.competition = undefined; sess.live.ceremony = undefined; sess.live.champagneCircle = undefined; sess.live.finished = false;
  sess.ceremonyBeat = "nominations"; sess.ceremonyHeld = null;
}

/** No whole-house event in session (the game starts inside the premiere entrances, where the board lists everyone as present). */
function calm(sess: any): void {
  sess.live.premiereEntrance = undefined; sess.live.champagneCircle = undefined; sess.live.pending = undefined; sess.live.competition = undefined; sess.live.ceremony = undefined; sess.ceremonyBeat = null;
  sess.ceremonyHeld = null; for (const [id, room] of sess.presenceBase ?? []) if (sess.presence.has(id)) sess.presence.set(id, room); // main's game start gathers the champagne circle: let everyone go back to where the house had them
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
    expect(sess.deferredRoomMoves.filter((d: any) => d.cause.source !== "plan-walk").length).toBe(0); // ORW-1444: the settle's own tick may hold planned walks for the next one
    const facts = sess.turnFacts({ snapshotId: v2.snapshotId });
    expect(facts.mustVoice).toContainEqual({ id: w, kind: "arrival" });
    expect(view.snapshotId).not.toBe(v2.snapshotId);
  });

  it("a move out of the player's room waits and comes back as a departure", async () => {
    let w = "";
    const { mcp, sess, me } = await settled(33, "s1-f", "m1", (x, who, ids) => { w = ids[0]!; x.presence.set(w, x.presence.get(who)); }); // standing with the player when the snapshot froze
    const pr = roomOf(sess, me);
    const other = pr === "kitchen" ? "backyard" : "kitchen";
    expect(sess.engineMoveNpc(w, other, cause)).toBe(false);
    expect(roomOf(sess, w)).toBe(pr);
    await mcp.callTool("noteMessage", { messageId: "m2", worldFirst: true });
    sess.settleWorld({ messageId: "m2", worldFirst: true });
    // The settle's commit for a waiting move (S1) earns the extra off-screen tick, whose hour scene may walk the houseguest on from where the waiting move put them (the scene reads the map); so with the minute map on, where the dice fall differently, the houseguest is out of the player's room but not necessarily where the move put them.
    if (MODE) expect(roomOf(sess, w)).not.toBe(pr); else expect(roomOf(sess, w)).toBe(other);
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
    const { mcp, sess, npcs } = await settled(35, "s1-h", "m1", (x, who, ids) => {
      x.presence.set(who, "living-room"); // the player already stands in the ceremony's room: they are not moved by it
      x.presenceBase?.set(who, "living-room");
      for (const id of ids) x.presence.set(id, "kitchen");
    });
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

  it("a whole-house event that also seats the player is applied at once; this turn's snapshot stays as settled and the next settle hands over the production items", async () => {
    const { mcp, sess, me, npcs, view } = await settled(36, "s1-i", "m1", (x, who, ids) => {
      x.presence.set(who, "kitchen"); x.presenceBase?.set(who, "kitchen");
      for (const id of ids) x.presence.set(id, "backyard");
    });
    const before = sess.turnFacts({ snapshotId: view.snapshotId });
    openCeremony(sess);
    sess.gatherForCeremony(true);
    expect(roomOf(sess, me)).toBe("living-room");
    expect(npcs.every((id: string) => roomOf(sess, id) === "living-room")).toBe(true);
    expect(sess.deferredRoomMoves.length).toBe(0);
    expect(sess.turnFacts({ snapshotId: view.snapshotId })).toEqual(before); // exactly what the settle returned, for the whole turn
    await mcp.callTool("noteMessage", { messageId: "m2", worldFirst: true });
    const v = sess.settleWorld({ messageId: "m2", worldFirst: true });
    expect(v.deferredApplied).toBe(0);
    const facts = sess.turnFacts({ snapshotId: v.snapshotId });
    expect(facts.mustVoice.filter((m: any) => m.kind === "production").map((m: any) => m.id).sort()).toEqual([...npcs].sort());
  });

});
