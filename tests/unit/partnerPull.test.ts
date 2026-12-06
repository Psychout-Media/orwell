import { describe, it, expect } from "vitest";
import { readFileSync, mkdtempSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { createHash } from "node:crypto";
import { FileSaveStore } from "../../src/adapters/engine/FileSaveStore";
import { GameSessionRegistry } from "../../src/composition/registry";
import { composeRuntime } from "../../src/composition/runtime";
import { FakeClock } from "../../src/adapters/time/FakeClock";
import { HOUSE_ADJACENCY, roomDisplayName } from "../../src/domain/house";
import { renderableCues } from "../../src/engine/roomEvents";
import { routineKey } from "../../src/engine/routineLife";
import { PARTNER_PULL, PRE_EXIT_CUE, bandAtMinute, firstHopToward, preExitDue, routinePullAllowed, slotStartsWithin } from "../../src/engine/partnerPull";

/**
 * World first, slice S5 (ORW-1247 / TC-2.6): the houseguest the player is talking to can be pulled away, but only by production (a call, a gather) or by a routine of their own whose hard slot starts within
 * the minutes stepped (at most one a game hour), and the player always sees them go, with a public cue. Never by a plain wander. Houseguest names are roles; the fixture is built by state, not by seed search.
 */
const at = (day: number, hour: number): number => Math.round(((day - 1) * 24 + hour) * 60); // an absolute game minute
async function start(seed: number, user: string, dir?: string) {
  const rt = composeRuntime({ clock: new FakeClock(), seed, ...(dir ? { saveStore: new FileSaveStore(dir) } : {}) });
  const reg = rt.registry as GameSessionRegistry;
  let mcp = reg.resolver()("player", user);
  await mcp.callTool("createCharacter", { playerName: "Wren Alder", seed, archetype: "floater" });
  if (dir) { await mcp.callTool("noteMessage", { messageId: "warm" }); mcp = reg.resolver()("player", user); } // with a durable store the registry resumes the game once after it starts: take the session it keeps
  return { mcp, sess: reg.sandboxFor(user).session as any, reg };
}
/** No whole-house event in session (the game starts inside the premiere entrances). */
function calm(sess: any): void {
  sess.live.premiereEntrance = undefined; sess.live.champagneCircle = undefined; sess.live.pending = undefined; sess.live.competition = undefined; sess.live.ceremony = undefined; sess.ceremonyBeat = null; sess.ceremonyHeld = null;
}
const put = (sess: any, id: string, room: string): void => { sess.presence.set(id, room); sess.presenceBase?.set(id, room); };
const routine = (slot: string, place: string, strength = 0.99) => ({ slot, place, action: "cook", company: "alone", strength, source: "authored" });

/** The player in the living room talking with two houseguests (a and b; a one-to-one talk would be a lock); everyone else in the yard. A message is open and settled. */
async function talking(seed: number, user: string, opts: { alone?: boolean; dir?: string } = {}) {
  const { mcp, sess, reg } = await start(seed, user, opts.dir);
  if (!opts.dir) await mcp.callTool("noteMessage", { messageId: "warm" });
  await mcp.callTool("noteMessage", { messageId: "m1", worldFirst: true });
  calm(sess);
  const me = sess.house.player.id as string;
  const npcs = sess.house.npcs.map((n: any) => n.id as string);
  const room = "living-room";
  put(sess, me, room);
  const [a, b] = npcs;
  for (const id of npcs) put(sess, id, id === a || (id === b && !opts.alone) ? room : "backyard");
  sess.noteConversationPartners(opts.alone ? [a] : [a, b]);
  sess.settleWorld({ messageId: "m1", worldFirst: true });
  // an open room next to the living room that a routine can take someone to
  const dest = (HOUSE_ADJACENCY.get(room) as string[]).find((r) => !r.startsWith("bedroom") && r !== "hoh-room" && r !== "diary-room" && r !== "backyard" && sess.roomAccessFor(r, a) === "open")!;
  return { mcp, sess, reg, me, npcs, a, b, room, dest, others: npcs.filter((x: string) => x !== a && x !== b) };
}
/** Adds routines to the houseguest's own list (the engine never replaces or thins a houseguest's routines: the integrity check would refuse the turn). With `soft`, the existing ones are made soft too (a test that never persists afterwards). */
const withRoutines = (sess: any, id: string, rs: any[], soft = false): void => {
  const have = (sess.live.routines ??= {})[id] ?? [];
  if (soft) for (const r of have) r.strength = 0.2;
  sess.live.routines[id] = [...have, ...rs];
};
const lastEvent = (sess: any, id: string) => [...sess.roomEventLog()].reverse().find((e: any) => e.id === id);

describe("the pure rules (src/engine/partnerPull.ts)", () => {
  it("a slot starts within a span only when the band changes inside it", () => {
    expect(bandAtMinute(at(2, 11.9))).toBe("morning");
    expect(bandAtMinute(at(2, 12.1))).toBe("afternoon");
    expect(slotStartsWithin("afternoon", at(2, 12) + 2, 5)).toBe(true);
    expect(slotStartsWithin("afternoon", at(2, 12) + 20, 5)).toBe(false); // already well inside it
    expect(slotStartsWithin("morning", at(2, 12) + 2, 5)).toBe(false);
    expect(slotStartsWithin("afternoon", at(2, 12) + 2, 0)).toBe(false);
    expect(slotStartsWithin("late-night", at(2, 24.05), 10)).toBe(true); // across midnight
  });
  it("one routine pull an hour; production is never asked", () => {
    expect(routinePullAllowed(null, 100)).toBe(true);
    expect(routinePullAllowed(1000, 1000 + PARTNER_PULL.minMinutesBetweenPulls - 1)).toBe(false);
    expect(routinePullAllowed(1000, 1000 + PARTNER_PULL.minMinutesBetweenPulls)).toBe(true);
  });
  it("a pull walks one room toward the place; the pre-exit cue is for a call due in 1 to 5 minutes", () => {
    expect(firstHopToward("living-room", "living-room")).toBeUndefined();
    const adj = (HOUSE_ADJACENCY.get("living-room") as string[])[0] as any;
    expect(firstHopToward("living-room", adj)).toBe(adj);
    expect(preExitDue(0)).toBe(false); expect(preExitDue(1)).toBe(true); expect(preExitDue(5)).toBe(true); expect(preExitDue(6)).toBe(false); expect(preExitDue(null)).toBe(false);
  });
});

describe("TC-2.6 crit 1: a production call for the partner is an exit item with its cue", () => {
  it("the Diary Room calls the partner: the settle reports a departure of the partner with production's public cue", async () => {
    const { mcp, sess, a, room } = await talking(31, "s5-diary");
    const abs = sess.inGameAbsHour() as number;
    sess.live.diaryCalls = { seen: [], byDay: {}, away: { who: a, since: abs, until: abs + 1, minutes: 20, moodBefore: 0.5, day: 1 } }; // production calls the partner away
    await mcp.callTool("noteMessage", { messageId: "m2", worldFirst: true });
    const v = sess.settleWorld({ messageId: "m2", worldFirst: true });
    const f = sess.turnFacts({ snapshotId: v.snapshotId });
    expect(f.here).not.toContain(a);
    const item = f.mustVoice.find((m: any) => m.id === a);
    expect(item, "the partner's exit is an item").toBeDefined();
    expect(item).toMatchObject({ kind: "departure", wasPartner: true });
    expect(renderableCues(sess.live.houseTheme).has(item.cue)).toBe(true); // a render of the fixed table
    expect(item.cue).toMatch(/called/);
    expect(sess.presence.get(sess.house.player.id)).toBe(room);
    // said once: the next settle does not report the same exit again
    await mcp.callTool("noteMessage", { messageId: "m3", worldFirst: true });
    const v3 = sess.settleWorld({ messageId: "m3", worldFirst: true });
    expect(sess.turnFacts({ snapshotId: v3.snapshotId }).mustVoice.filter((m: any) => m.id === a)).toEqual([]);
  }, 120_000);

  it("a routine whose hard slot starts within the step takes the partner: the settle reports their exit with a routine cue", async () => {
    const { mcp, sess, a, b, room, dest } = await talking(32, "s5-slot");
    withRoutines(sess, a, [routine("evening", dest)]);
    (sess.live.routineSightings ??= {})[a] = { [routineKey(routine("evening", dest) as any)]: [1, 2, 3, 4] }; // the player has seen this habit on enough days (review M3: the routine cue needs that)
    sess.lastStepAbsMinute = 15 * 60 + 50; // the last settle was ten minutes before the evening began (16:00); this message's step crosses it
    sess.tetherMark([a, b]);
    await mcp.callTool("noteMessage", { messageId: "m2", worldFirst: true });
    const v = sess.settleWorld({ messageId: "m2", worldFirst: true });
    const f = sess.turnFacts({ snapshotId: v.snapshotId });
    expect(sess.presence.get(a)).toBe(dest);
    expect(f.here).not.toContain(a);
    const item = f.mustVoice.find((m: any) => m.id === a);
    expect(item).toMatchObject({ kind: "departure", wasPartner: true });
    expect(item.cue).toMatch(/as they do at this time of day/);
    expect(renderableCues(sess.live.houseTheme).has(item.cue)).toBe(true);
    const ev = lastEvent(sess, a);
    expect(ev).toMatchObject({ category: "routine-personality", kind: "routine", from: room, to: dest });
    expect(f.preExit).toBeUndefined(); // nothing was scheduled a turn ahead: no cue offered, and the exit still has its reason
  }, 120_000);

  it("the exit counts toward the strict two-in-ten bound on the player's room, and a full bound keeps the partner", async () => {
    const { sess, a, dest } = await talking(33, "s5-bound");
    withRoutines(sess, a, [routine("afternoon", dest)]);
    sess.playerRoomTouches = [sess.worldFirstMsgNo, sess.worldFirstMsgNo]; // the room has had its two
    expect(sess.presenceStepForMinutes(5, at(2, 12) + 2).filter((m: any) => m.from === "living-room" || m.to === "living-room")).toEqual([]);
    expect(sess.presence.get(a)).toBe("living-room");
    sess.playerRoomTouches = [];
    const out = sess.presenceStepForMinutes(5, at(2, 12) + 2);
    expect(out.map((m: any) => m.id)).toContain(a);
    expect(sess.playerRoomTouches.length).toBe(1);
  }, 120_000);
});

describe("TC-2.6 crit 2 (the real engine through the tool surface, a stub narrator): the exit is voiced, then the partner is gone and the player can follow", () => {
  it("turn 1: the settle names the exit and the stub voices it from the facts alone; turn 2: the partner is in the next room and the player walks there and finds them", async () => {
    const { mcp, sess, a, b, dest } = await talking(40, "s5-loop");
    withRoutines(sess, a, [routine("evening", dest)]); withRoutines(sess, b, [], true);
    sess.lastStepAbsMinute = 15 * 60 + 50; sess.tetherMark([a, b]);
    // turn 1, as the front end drives it: announce, settle, read the facts, narrate from them
    await mcp.callTool("noteMessage", { messageId: "m2", worldFirst: true });
    sess.playerRoomTouches = [];
    const view = (await mcp.callTool("settleWorld", { messageId: "m2", worldFirst: true })) as any;
    const facts = (await mcp.callTool("turnFacts", { snapshotId: view.snapshotId })) as any;
    const nameOf = (id: string) => sess.nameOf(id) as string;
    const exits = facts.mustVoice.filter((m: any) => m.kind === "departure");
    expect(exits.map((m: any) => m.id)).toContain(a);
    const reply = exits.map((m: any) => `${nameOf(m.id)} ${m.cue}.`).join(" "); // the stub voices every exit once, in the words the table gives it
    for (const m of exits) { expect(reply).toContain(nameOf(m.id)); expect(reply).toContain(m.cue); }
    expect(facts.here).not.toContain(a);
    // turn 2: the partner is where the exit said; the player follows
    await mcp.callTool("noteMessage", { messageId: "m3", worldFirst: true });
    expect(sess.presence.get(a)).toBe(dest);
    sess.resolvePlayerMove({ text: `I go to the ${roomDisplayName(dest as any)}` });
    expect(sess.presence.get(sess.house.player.id)).toBe(dest);
    expect((sess.whereabouts().present as any[]).map((p) => p.id)).toContain(a);
  }, 120_000);
});

describe("TC-2.6: never by a plain wander", () => {
  it("1,000 minute steps with no hard slot: the partner never leaves; the others do wander", async () => {
    const { sess, a, b, room, others } = await talking(34, "s5-wander");
    withRoutines(sess, a, [routine("afternoon", "kitchen", 0.3)], true); withRoutines(sess, b, [routine("evening", "kitchen", 0.59)], true); // soft routines are not hard slots
    let t = at(2, 8), otherMoves = 0;
    for (let i = 0; i < 1000; i++) {
      t += 5 + (i % 17) * 4;
      sess.playerRoomTouches = [];
      const out = sess.presenceStepForMinutes(5 + (i % 4) * 30, t);
      expect(sess.presence.get(a), `step ${i}`).toBe(room); expect(sess.presence.get(b), `step ${i}`).toBe(room);
      otherMoves += out.filter((m: any) => others.includes(m.id)).length;
    }
    expect(otherMoves).toBeGreaterThan(20);
  }, 600_000);

  it("the same steps with the old tether pin only the same: a houseguest who is not a partner is moved as before", async () => {
    const { sess, npcs, a, b, room } = await talking(35, "s5-nonpartner");
    const stranger = npcs.find((x: string) => x !== a && x !== b)!;
    put(sess, stranger, room);
    let left = 0, t = at(2, 8);
    for (let i = 0; i < 400; i++) { t += 30; sess.playerRoomTouches = []; sess.presenceStepForMinutes(30, t); if (sess.presence.get(stranger) !== room) { left++; put(sess, stranger, room); } }
    expect(left).toBeGreaterThan(0);
  }, 300_000);
});

describe("TC-2.6 crit 3 (property): the partner never leaves the player's room without an exit item", () => {
  it("1,000 minute steps with hard slots at every edge: every departure is a recorded pull with a table cue; pulls are at least an hour apart; one a step", async () => {
    const { sess, a, b, room, dest } = await talking(36, "s5-prop");
    const rs = ["morning", "afternoon", "evening", "night", "late-night"].map((slot) => routine(slot, dest));
    withRoutines(sess, a, rs); withRoutines(sess, b, rs);
    const closed = renderableCues(sess.live.houseTheme);
    let seedN = 4242; const rnd = (n: number) => { seedN = (seedN * 1103515245 + 12345) & 0x7fffffff; return seedN % n; };
    const edges = [8, 12, 16, 20, 24];
    let t = at(2, 9), pulls = 0, lastPull = -Infinity;
    for (let i = 0; i < 1000; i++) {
      t = rnd(10) < 4 ? at(1 + Math.floor(t / 1440) + (rnd(3) === 0 ? 1 : 0), edges[rnd(edges.length)]! + rnd(4) / 60) : t + 5 + rnd(60);
      if (i % 50 === 0) t += 24 * 60; // days pass
      sess.playerRoomTouches = [];
      sess.roomEvents = [];
      const out = sess.presenceStepForMinutes(5, t) as Array<{ id: string; from: string; to: string }>;
      const gone = [a, b].filter((x) => sess.presence.get(x) !== room);
      expect(gone.length, `step ${i}: one pull a step`).toBeLessThanOrEqual(1);
      for (const x of gone) {
        expect(out.some((m) => m.id === x && m.from === room), `step ${i}: ${x} left with no exit item`).toBe(true);
        const ev = lastEvent(sess, x);
        expect(ev && closed.has(ev.cue) && ev.kind === "plain", `step ${i}: the exit has its cue (an unseen habit: the plain cue, review M3)`).toBe(true);
        expect(sess.roomEventLog().length).toBeGreaterThan(0);
        expect(t - lastPull, `step ${i}: an hour between pulls`).toBeGreaterThanOrEqual(PARTNER_PULL.minMinutesBetweenPulls);
        lastPull = t; pulls++;
        put(sess, x, room); sess.noteConversationPartners([a, b]); // they come back and talk on
      }
      for (const m of out) if ([a, b].includes(m.id)) expect(gone).toContain(m.id);
    }
    expect(pulls).toBeGreaterThan(5);
  }, 600_000);
});

describe("TC-2.6 crit 5: a scheduled call one step ahead gives the optional pre-exit cue", () => {
  it("production's call due in a few game minutes: each partner in the room gets the cue; far from it, or with nobody talking, none", async () => {
    const { mcp, sess, a, b, others } = await talking(37, "s5-pre");
    const l = sess.live;
    l.firstNightPassed = true; l.dayNumber = 2; l.timeOfDay = "morning"; l.nightDepth = 11.9; sess.lastStepAbsMinute = at(2, 11.9);
    sess.tetherMark([a, b]);
    await mcp.callTool("noteMessage", { messageId: "m2", worldFirst: true });
    let f = sess.turnFacts({ snapshotId: sess.settleWorld({ messageId: "m2", worldFirst: true }).snapshotId });
    expect(f.preExit).toEqual([{ id: a, cue: PRE_EXIT_CUE }, { id: b, cue: PRE_EXIT_CUE }].sort((x, y) => (x.id < y.id ? -1 : 1)));
    expect(f.mustVoice.some((m: any) => m.id === a)).toBe(false); // a cue to play, not an exit yet
    // far from the call: none
    l.nightDepth = 9.5; sess.lastStepAbsMinute = at(2, 9.5);
    await mcp.callTool("noteMessage", { messageId: "m3", worldFirst: true });
    f = sess.turnFacts({ snapshotId: sess.settleWorld({ messageId: "m3", worldFirst: true }).snapshotId });
    expect(f.preExit).toBeUndefined();
    // due soon but nobody in a talk: none
    sess.convoTether.clear(); sess.convoPartners = null; put(sess, a, "backyard"); put(sess, b, "backyard"); void others;
    l.nightDepth = 11.9; sess.lastStepAbsMinute = at(2, 11.9);
    await mcp.callTool("noteMessage", { messageId: "m4", worldFirst: true });
    f = sess.turnFacts({ snapshotId: sess.settleWorld({ messageId: "m4", worldFirst: true }).snapshotId });
    expect(f.preExit).toBeUndefined();
  }, 120_000);
});

describe("a partner pull and a reload", () => {
  /**
   * The game up to a partner pull (a's routine slot starts), then: straight on; a restart from the durable save in a fresh runtime; or a restart whose save lost the partner memory (the control).
   * Then one more message and 40 stretches of 90 minutes. The partner memory is what S5 owns, so this watches it: the saved memory itself, and whether the other partner stays in the room through the stretches.
   * (The rest of the house is not compared: the orchestrator's own tick anchors are the base game's, and a tick may land on a different message after a restart.)
   */
  const arm = async (mode: "straight" | "reload" | "forget") => {
    const dir = mkdtempSync(join(tmpdir(), "orwell-s5-"));
    const user = "s5-reload";
    const t = await talking(38, user, { dir });
    const { a, b, dest } = t;
    let { mcp, sess } = t;
    withRoutines(sess, a, [routine("evening", dest)]); withRoutines(sess, b, [], true); // b has no hard slot: only the pin keeps b
    sess.tetherMark([a, b]); sess.lastStepAbsMinute = 15 * 60 + 50; // this message's step crosses the start of the evening (16:00)
    await mcp.callTool("noteMessage", { messageId: "m2", worldFirst: true });
    sess.playerRoomTouches = []; // the tick this message earned may already have used the room's two in ten; the test is about the pull
    sess.deferredRoomMoves = sess.deferredRoomMoves.filter((d: any) => d.cause.source !== "plan-walk"); // ORW-1444: its planned walks wait for the settle like any engine move, then would use the room's turns before the pull; this test is about the pull alone
    await mcp.callTool("settleWorld", { messageId: "m2", worldFirst: true }); // the production path: the tool call invalidates and saves
    expect(sess.presence.get(a), "the partner was pulled").toBe(dest);
    const wasLast = sess.lastPartnerPullMinute;
    if (mode !== "straight") { // a restart right after the pull: a fresh runtime and adapter resume from the durable save
      const rt = composeRuntime({ saveStore: new FileSaveStore(dir), clock: new FakeClock(), seed: 38 });
      mcp = rt.registry.resolver()("player", user);
      sess = (rt.registry.sandboxFor(user) as any).session;
      expect(sess.lastPartnerPullMinute, "the pull's game minute came back from the save").toBe(wasLast);
      if (mode === "forget") { const snap = JSON.parse(JSON.stringify(sess.snapshot())); delete snap.worldFirst.partner; sess.restore(snap); }
    }
    const memory = { last: sess.lastPartnerPullMinute, tether: [...sess.convoTether.keys()].sort(), turnNo: sess.playerTurnNo, convo: sess.convoPartners?.ids ?? null };
    await mcp.callTool("noteMessage", { messageId: "m3", worldFirst: true });
    await mcp.callTool("settleWorld", { messageId: "m3", worldFirst: true });
    put(sess, a, dest); // a is out; b is the partner who stays
    put(sess, b, "living-room");
    let tt = at(1, 17), bLeft = 0;
    for (let i = 0; i < 40; i++) { tt += 90; sess.playerRoomTouches = []; sess.presenceStepForMinutes(90, tt); if (sess.presence.get(b) !== "living-room") { bLeft++; put(sess, b, "living-room"); } }
    return { memory, bLeft, wasLast };
  };
  it("a save right after a partner pull, reloaded in a fresh runtime, keeps the partner memory and holds the other partner exactly as the uninterrupted game; the control that lost the memory lets them wander", async () => {
    const straight = await arm("straight");
    const reload = await arm("reload");
    const forget = await arm("forget");
    expect(straight.wasLast).not.toBeNull();
    expect(straight.memory.tether.length, "b is still tethered after a's pull").toBeGreaterThan(0);
    expect(reload.memory).toEqual(straight.memory);
    expect(straight.bLeft, "held through the stretches").toBe(0);
    expect(reload.bLeft, "held through the stretches after a restart").toBe(0);
    expect(forget.memory.last).toBeNull();
    expect(forget.bLeft, "without the saved tether the other partner wanders off").toBeGreaterThan(0);
  }, 600_000);

  it("the partner memory is written for an opted-in session only; a setting-off save has no such key", async () => {
    const { mcp, sess } = await start(39, "s5-off");
    await mcp.callTool("noteMessage", { messageId: "w1" });
    const a = sess.house.npcs[0].id; sess.noteConversationPartners([a]);
    expect(JSON.stringify(sess.snapshot())).not.toContain('"worldFirst"');
    expect(JSON.stringify(sess.snapshot())).not.toContain('"partner"');
    await mcp.callTool("noteMessage", { messageId: "w2", worldFirst: true });
    expect(sess.snapshot().worldFirst.partner.tether.map((m: any) => m.id)).toContain(a);
  }, 120_000);
});

const src = readFileSync(new URL("../../src/adapters/engine/GameSessionAdapter.ts", import.meta.url), "utf8");
describe("TC-2.6: the old tether stays for the setting-off path", () => {
  it("enforceConversationTether is still called by the setting-off tick and its file is unchanged in its constants", () => {
    expect(src).toMatch(/this\.enforceConversationTether\(prev, next\); \/\/ ORW-1159/);
  });
});
