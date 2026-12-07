import { describe, it, expect } from "vitest";
import { createHash } from "node:crypto";
import { GameSessionRegistry } from "../../src/composition/registry";
import { composeRuntime } from "../../src/composition/runtime";
import { FakeClock } from "../../src/adapters/time/FakeClock";
import { HOUSE_ROOMS } from "../../src/domain/house";
import { roomRef } from "../../src/engine/roomLabels";
import { SeededRandom } from "../../src/adapters/random/SeededRandom";
import { decideSummon, SUMMON_CUES } from "../../src/engine/summonRule";

/**
 * World first, slice S9 (ORW-1247 / TC-2.10): when the player calls a houseguest who is in ANOTHER room, the engine decides. Free (awake, in the house, not in a locked private talk, not held by a ceremony, not
 * refusing by their own state): they come, as an arrival with the public cue "comes over when you call" (next door or in view: this turn; across the house: an on-the-way answer now, the arrival at the next settle).
 * Otherwise they do not come and the player is told only what they could see or hear. A summons outranks the houseguest's idle move. Houseguest names never appear in the engine tests: roles only.
 */
async function start(seed: number, user: string) {
  const reg = composeRuntime({ clock: new FakeClock(), seed }).registry as GameSessionRegistry;
  const mcp = reg.resolver()("player", user);
  await mcp.callTool("createCharacter", { playerName: "The Player", seed, archetype: "floater" });
  const sess = reg.sandboxFor(user).session as any;
  return { mcp, sess };
}
const open = (m: string) => ({ messageId: m, worldFirst: true });
const ALL_ROOM_WORDS = HOUSE_ROOMS.flatMap((r) => [roomRef(r, undefined, true), roomRef(r, undefined, false)]);
/** Every way the engine may say a room this season, themed names included, plus the plain words. */
const roomWords = (sess: any): string[] => [...ALL_ROOM_WORDS, ...HOUSE_ROOMS.flatMap((r) => [sess.roomRefOf(r, true), sess.roomRefOf(r, false)])];
const anyRoom = (sess: any) => new RegExp(roomWords(sess).map((w) => w.replace(/[.*+?^${}()|[\]\\]/g, "\\$&")).join("|"), "i");

/** A turn with the player in the living room, three houseguests placed: `near` in the lounge (next door, behind a closed door), `far` in a bedroom (across the house), `view` in the kitchen (in view). Everyone awake; consent given. */
async function turn(seed: number, user: string, opts: { asleep?: "near" | "far" | "view"; consent?: boolean } = {}) {
  const { mcp, sess } = await start(seed, user);
  await mcp.callTool("noteMessage", { messageId: "warm" });
  await mcp.callTool("noteMessage", open("m1"));
  sess.live.pending = undefined; sess.live.competition = undefined; sess.live.ceremony = undefined; sess.live.champagneCircle = undefined; sess.live.finished = false; sess.ceremonyBeat = null; // no whole-house event is open
  const me = sess.house.player.id as string;
  const [near, far, view, idle] = sess.house.npcs.map((n: any) => n.id as string);
  const put = (id: string, room: string) => { sess.presence.set(id, room); sess.presenceBase?.set(id, room); };
  put(me, "living-room"); put(near!, "lounge"); put(far!, "bedroom-b"); put(view!, "kitchen"); put(idle!, "living-room");
  const who: Record<string, string> = { near: near!, far: far!, view: view! };
  const sleeper = opts.asleep ? who[opts.asleep]! : undefined;
  sess.awakeNow = () => new Set(sess.house.npcs.map((n: any) => n.id).filter((id: string) => id !== sleeper));
  sess.talkAloneConsent = () => opts.consent !== false;
  return { mcp, sess, me, near: near!, far: far!, view: view!, idle: idle!, put };
}
const room = (sess: any, id: string) => sess.presence.get(id);
const settle = (sess: any, m: string) => sess.settleWorld(open(m));

describe("the summon rule (pure)", () => {
  const free = { sameRoom: false, playerReachable: true, here: true, awake: true, heldByEvent: false, lockedTalk: false, refuses: false, near: false, visible: false, settled: false };
  it("asleep, held, locked or refusing: not coming; free and near: comes; free and far: on the way", () => {
    expect(decideSummon({ ...free, awake: false })?.outcome).toBe("not-coming");
    expect(decideSummon({ ...free, heldByEvent: true })?.outcome).toBe("not-coming");
    expect(decideSummon({ ...free, lockedTalk: true })?.outcome).toBe("not-coming");
    expect(decideSummon({ ...free, refuses: true, near: true })?.outcome).toBe("not-coming");
    expect(decideSummon({ ...free, here: false })?.outcome).toBe("not-coming");
    expect(decideSummon({ ...free, playerReachable: false })?.outcome).toBe("not-coming");
    expect(decideSummon({ ...free, near: true })?.outcome).toBe("comes");
    expect(decideSummon(free)?.outcome).toBe("on-the-way");
    expect(decideSummon({ ...free, near: true, settled: true })?.outcome).toBe("on-the-way"); // the settle already ran: nobody can arrive this turn
    expect(decideSummon({ ...free, sameRoom: true })).toBeNull(); // the same room is the zones rule's
  });
  it("every cue is from the fixed table and names no room; the hidden reason never changes the words for someone out of sight", () => {
    const reasons = [{ awake: false }, { heldByEvent: true }, { lockedTalk: true }, { refuses: true }, { here: false }];
    const far = reasons.map((r) => decideSummon({ ...free, ...r })!.cue);
    expect(new Set(far).size).toBe(1);
    expect(far[0]).toBe(SUMMON_CUES.noAnswer);
    const seenAwake = decideSummon({ ...free, refuses: true, near: true, visible: true })!.cue;
    const seenAsleep = decideSummon({ ...free, awake: false, near: true, visible: true })!.cue;
    expect(seenAwake).toBe(SUMMON_CUES.staysPut);
    expect(seenAsleep).toBe(SUMMON_CUES.asleepInView);
    for (const c of Object.values(SUMMON_CUES)) for (const w of ALL_ROOM_WORDS) expect(c.toLowerCase()).not.toContain(w.toLowerCase());
  });
});

describe("TC-2.10 acceptance, engine", () => {
  it("crit 1: a houseguest who is asleep does not come; the text names no room; nothing moves", async () => {
    const { sess, far } = await turn(51, "s9-a", { asleep: "far" });
    const before = room(sess, far);
    const r = sess.summonHouseguest({ id: far, messageId: "m1" });
    expect(r.outcome).toBe("not-coming");
    expect(r.cue).toBe(SUMMON_CUES.noAnswer);
    expect(r.lead).toBeUndefined();
    expect(JSON.stringify(r)).not.toMatch(anyRoom(sess));
    settle(sess, "m1");
    expect(room(sess, far)).toBe(before);
  });

  it("crit 2: someone free next door comes this turn, as an arrival with the cue", async () => {
    const { sess, me, near } = await turn(52, "s9-b");
    const r = sess.summonHouseguest({ id: near, messageId: "m1" });
    expect(r).toEqual({ outcome: "comes", cue: "comes over when you call" });
    expect(room(sess, near)).toBe("lounge"); // the arrival is the settle's, so it is a must-voice item of this turn
    const v = settle(sess, "m1");
    expect(room(sess, near)).toBe(room(sess, me));
    expect(v.deferredApplied).toBe(1);
    const facts = sess.turnFacts({ snapshotId: v.snapshotId });
    expect(facts.mustVoice).toContainEqual({ id: near, kind: "arrival" });
    expect(facts.here).toContain(near);
    const ev = sess.roomEventLog().filter((e: any) => e.id === near).pop();
    expect(ev).toMatchObject({ kind: "summoned", to: "living-room", cue: "comes over when you call" });
    expect(sess.summonAnswerFor("m1")).toEqual({ name: sess.nameOf(near), outcome: "comes", cue: "comes over when you call" });
  });

  it("someone free in view comes this turn too", async () => {
    const { sess, me, view } = await turn(52, "s9-b2");
    expect(sess.summonHouseguest({ id: view, messageId: "m1" }).outcome).toBe("comes");
    settle(sess, "m1");
    expect(room(sess, view)).toBe(room(sess, me));
  });

  it("crit 3: someone across the house is on the way now and arrives at the next settle", async () => {
    const { mcp, sess, me, far } = await turn(53, "s9-c");
    const r = sess.summonHouseguest({ id: far, messageId: "m1" });
    expect(r.outcome).toBe("on-the-way");
    expect(r.cue).toBe(SUMMON_CUES.onTheWay);
    settle(sess, "m1");
    expect(room(sess, far)).toBe("bedroom-b");
    await mcp.callTool("noteMessage", open("m2"));
    const v = settle(sess, "m2");
    expect(room(sess, far)).toBe(room(sess, me));
    expect(sess.turnFacts({ snapshotId: v.snapshotId }).mustVoice).toContainEqual({ id: far, kind: "arrival" });
    expect(sess.roomEventLog().filter((e: any) => e.id === far).pop()).toMatchObject({ kind: "summoned", cue: "comes over when you call" });
  });

  it("an arrival goes to where the player is at the settle, not where they were when they called", async () => {
    const { sess, me, near } = await turn(53, "s9-c2");
    sess.summonHouseguest({ id: near, messageId: "m1" });
    sess.presence.set(me, "kitchen");
    settle(sess, "m1");
    expect(room(sess, near)).toBe("kitchen");
  });

  it("crit 5: a lead only when the player watched them go; never otherwise, never after two turns", async () => {
    // watched: the houseguest left the player's own room for the lounge, in plain sight, this turn
    const w = await turn(54, "s9-d1", { consent: false });
    w.put(w.idle, "living-room");
    w.sess.settleWorld(open("m1"));
    await w.mcp.callTool("noteMessage", open("m2"));
    w.sess.engineMoveNpc(w.idle, "lounge", { category: "routine-personality", source: "walk-out" });
    w.sess.settleWorld(open("m2")); // the walk-out waited for the settle and is applied now, in the player's sight
    expect(room(w.sess, w.idle)).toBe("lounge");
    const lead = w.sess.summonHouseguest({ id: w.idle, messageId: "m2" });
    expect(lead.outcome).toBe("not-coming");
    expect(lead.lead).toEqual({ roomName: w.sess.roomRefOf("lounge") });
    // the same houseguest, never watched: no room named anywhere
    const n = await turn(54, "s9-d2", { consent: false });
    const r = n.sess.summonHouseguest({ id: n.near, messageId: "m1" });
    expect(r.outcome).toBe("not-coming");
    expect(r.lead).toBeUndefined();
    expect(JSON.stringify(r)).not.toMatch(anyRoom(n.sess));
    // watched, but two turns ago
    const o = await turn(54, "s9-d3", { consent: false });
    o.sess.settleWorld(open("m1"));
    await o.mcp.callTool("noteMessage", open("m2"));
    o.sess.engineMoveNpc(o.idle, "lounge", { category: "routine-personality", source: "walk-out" });
    o.sess.settleWorld(open("m2"));
    await o.mcp.callTool("noteMessage", open("m3"));
    await o.mcp.callTool("noteMessage", open("m4"));
    o.sess.settleWorld(open("m4"));
    expect(o.sess.summonHouseguest({ id: o.idle, messageId: "m4" }).lead).toBeUndefined();
  });

  it("someone in view who refuses stays where they are; the cue shows what the player can see only", async () => {
    const { sess, view } = await turn(55, "s9-e", { consent: false });
    const r = sess.summonHouseguest({ id: view, messageId: "m1" });
    expect(r).toEqual({ outcome: "not-coming", cue: SUMMON_CUES.staysPut });
    const s = await turn(55, "s9-e2", { asleep: "view" });
    expect(s.sess.summonHouseguest({ id: s.view, messageId: "m1" })).toEqual({ outcome: "not-coming", cue: SUMMON_CUES.asleepInView });
  });

  it("a locked private talk with someone else: nobody walks in", async () => {
    const { sess, me, near, idle } = await turn(56, "s9-f");
    sess.live.talkHold = { npc: idle, room: room(sess, me), until: sess.absHour() + 2, private: true };
    expect(sess.summonHouseguest({ id: near, messageId: "m1" }).outcome).toBe("not-coming");
    settle(sess, "m1");
    expect(room(sess, near)).toBe("lounge");
  });

  it("a ceremony holds them", async () => {
    const { sess, near } = await turn(57, "s9-g");
    sess.live.pending = undefined; sess.live.competition = undefined; sess.live.ceremony = undefined; sess.live.champagneCircle = undefined; sess.live.finished = false;
    sess.ceremonyBeat = "nominations"; sess.ceremonyHeld = null;
    expect(sess.summonHouseguest({ id: near, messageId: "m1" }).outcome).toBe("not-coming");
  });

  it("someone production has not let into the house yet, or the player in the diary room: not coming", async () => {
    const { sess, near, me } = await turn(58, "s9-h");
    sess.notYetArrived = () => new Set([near]);
    expect(sess.summonHouseguest({ id: near, messageId: "m1" }).outcome).toBe("not-coming");
    const d = await turn(58, "s9-h2");
    d.sess.presence.set(d.me, "diary-room");
    expect(d.sess.summonHouseguest({ id: d.near, messageId: "m1" }).outcome).toBe("not-coming");
    expect(me).toBeTruthy();
  });

  it("not applicable: the same room, an unknown id, the player, a message that did not opt in", async () => {
    const { sess, me, idle, mcp } = await turn(59, "s9-i");
    expect(sess.summonHouseguest({ id: idle, messageId: "m1" })).toBeNull();
    expect(sess.summonHouseguest({ id: "npc:nobody", messageId: "m1" })).toBeNull();
    expect(sess.summonHouseguest({ id: me, messageId: "m1" })).toBeNull();
    expect(sess.summonHouseguest({ id: idle, messageId: "other" })).toBeNull();
    await mcp.callTool("noteMessage", { messageId: "plain" });
    expect(sess.summonHouseguest({ id: idle, messageId: "plain" })).toBeNull();
  });

  it("a retry of the same message returns the same answer and queues nothing twice; a second houseguest in one message gets their own answer (ORW-1520)", async () => {
    const { sess, near, far, me } = await turn(60, "s9-j");
    const a = sess.summonHouseguest({ id: near, messageId: "m1" });
    const before = JSON.stringify(sess.summonPending);
    expect(sess.summonHouseguest({ id: near, messageId: "m1" })).toEqual(a);
    expect(JSON.stringify(sess.summonPending)).toBe(before);
    expect(sess.summonHouseguest({ id: far, messageId: "m1" }).outcome).toBe("on-the-way");
    settle(sess, "m1");
    expect(room(sess, far)).not.toBe(room(sess, me)); // across the house: still walking
    expect(room(sess, near)).toBe(room(sess, me));
  });

  it("called after the settle already ran, an arrival cannot happen this turn: on the way", async () => {
    const { sess, near } = await turn(61, "s9-k");
    settle(sess, "m1");
    expect(sess.summonHouseguest({ id: near, messageId: "m1" }).outcome).toBe("on-the-way");
  });
});

describe("review R fixes", () => {
  it("M1: someone not in the house is never seen: no answer comes, even with a stale seat in a visible room", async () => {
    const t = await turn(71, "s9-r1");
    t.put(t.view, "kitchen"); // visible from the living room
    t.sess.notYetArrived = () => new Set([t.view]);
    expect(t.sess.summonHouseguest({ id: t.view, messageId: "m1" })).toEqual({ outcome: "not-coming", cue: SUMMON_CUES.noAnswer });
    const d = await turn(71, "s9-r2");
    d.put(d.view, "kitchen");
    d.sess.diaryAwayIds = () => new Set([d.view]);
    expect(d.sess.summonHouseguest({ id: d.view, messageId: "m1" })).toEqual({ outcome: "not-coming", cue: SUMMON_CUES.noAnswer });
  });

  it("M2: promised, then asleep before the next settle: the next answer is not-coming with the fixed cue, and nobody arrives", async () => {
    const { mcp, sess, me, far } = await turn(72, "s9-r3");
    expect(sess.summonHouseguest({ id: far, messageId: "m1" }).outcome).toBe("on-the-way");
    settle(sess, "m1");
    await mcp.callTool("noteMessage", open("m2"));
    sess.awakeNow = () => new Set(sess.house.npcs.map((n: any) => n.id).filter((id: string) => id !== far));
    const v = settle(sess, "m2");
    expect(room(sess, far)).not.toBe(room(sess, me));
    expect(sess.turnFacts({ snapshotId: v.snapshotId }).mustVoice.some((m: any) => m.id === far)).toBe(false);
    expect(sess.summonAnswerFor("m2")).toEqual({ name: sess.nameOf(far), outcome: "not-coming", cue: "does not come after all" });
    expect(JSON.stringify(sess.summonAnswerFor("m2"))).not.toMatch(anyRoom(sess));
  });

  it("M2: promised and the player went to the diary room: held without a retraction (ORW-1519); and promised and still free: arrival, no retraction", async () => {
    const a = await turn(73, "s9-r4");
    a.sess.summonHouseguest({ id: a.far, messageId: "m1" });
    settle(a.sess, "m1");
    await a.mcp.callTool("noteMessage", open("m2"));
    a.sess.presence.set(a.me, "diary-room");
    settle(a.sess, "m2");
    expect(a.sess.summonAnswerFor("m2")).toBeNull();
    expect(a.sess.deferredMoveStats()).toMatchObject({ retried: 1, dropped: 0, pending: 1 });
    const b = await turn(73, "s9-r5");
    b.sess.summonHouseguest({ id: b.far, messageId: "m1" });
    settle(b.sess, "m1");
    await b.mcp.callTool("noteMessage", open("m2"));
    b.put(b.far, "bedroom-b"); // wherever the clock left them
    b.put(b.me, "kitchen"); // the player moved: the arrival goes to where they are NOW
    const v = settle(b.sess, "m2");
    expect(room(b.sess, b.far)).toBe("kitchen");
    expect(b.sess.turnFacts({ snapshotId: v.snapshotId }).mustVoice).toContainEqual({ id: b.far, kind: "arrival" });
    expect(b.sess.summonAnswerFor("m2")).toBeNull();
  });
});

describe("a summons outranks an idle move", () => {
  it("an idle engine move of the called houseguest is refused until they have arrived", async () => {
    const { mcp, sess, me, far } = await turn(62, "s9-l");
    sess.summonHouseguest({ id: far, messageId: "m1" });
    settle(sess, "m1");
    expect(sess.engineMoveNpc(far, "bathroom", { category: "routine-personality", source: "walk-out" })).toBe(false);
    expect(room(sess, far)).toBe("bedroom-b");
    await mcp.callTool("noteMessage", open("m2"));
    settle(sess, "m2");
    expect(room(sess, far)).toBe(room(sess, me));
  });

  it("the off-screen tick's weighted pass does not wander them off before they arrive", async () => {
    const { mcp, sess, me, far } = await turn(63, "s9-m");
    sess.summonHouseguest({ id: far, messageId: "m1" });
    settle(sess, "m1");
    for (let i = 0; i < 12; i++) sess.presenceTick();
    expect(room(sess, far)).toBe("bedroom-b");
    await mcp.callTool("noteMessage", open("m2"));
    settle(sess, "m2");
    expect(room(sess, far)).toBe(room(sess, me));
  });

  it("a settle that never comes does not hold the houseguest for ever", async () => {
    const { mcp, sess, far } = await turn(62, "s9-l2");
    sess.summonHouseguest({ id: far, messageId: "m1" });
    for (const m of ["m2", "m3", "m4"]) await mcp.callTool("noteMessage", open(m));
    expect(sess.summonHeld(far)).toBe(false);
    expect(sess.engineMoveNpc(far, "bathroom", { category: "routine-personality", source: "walk-out" })).toBe(true);
    settle(sess, "m4");
    expect(sess.summonPending).toEqual([]);
    expect(room(sess, far)).toBe("bathroom");
  });

  it("a production call outranks the summons", async () => {
    const { sess, far } = await turn(64, "s9-n");
    sess.summonHouseguest({ id: far, messageId: "m1" });
    expect(sess.engineMoveNpc(far, "living-room", { category: "show-pacing", source: "ceremony-gather" }, { atOnce: true })).toBe(true);
    expect(room(sess, far)).toBe("living-room");
  });

  it("an un-opted message releases an on-the-way houseguest: they arrive, never dropped", async () => {
    const { mcp, sess, me, far } = await turn(65, "s9-o");
    sess.summonHouseguest({ id: far, messageId: "m1" });
    settle(sess, "m1");
    await mcp.callTool("noteMessage", { messageId: "plain" });
    expect(room(sess, far)).toBe(room(sess, me));
    expect(sess.summonPending).toEqual([]);
  });
});

describe("what it writes, and what it leaves alone", () => {
  it("writes the player-facing room (with the tenure reset and the zone cleared of any arrival) and nothing of the society's: base map and shared stream untouched", async () => {
    const run = async (call: boolean) => {
      const t = await turn(66, "s9-p");
      t.sess.persist = () => {}; // no off-screen tick between the summons and the reading: the tick reads the player-facing map, as it does after any move
      const baseBefore = JSON.stringify([...t.sess.presenceBase]);
      const tenure = t.sess.presenceTenure?.get(t.near);
      if (call) t.sess.summonHouseguest({ id: t.near, messageId: "m1" });
      settle(t.sess, "m1");
      return { baseBefore, base: JSON.stringify([...t.sess.presenceBase]), room: room(t.sess, t.near), tenureBefore: tenure, tenure: t.sess.presenceTenure?.get(t.near) };
    };
    const a = await run(true), b = await run(false);
    expect(a.base).toBe(a.baseBefore);
    expect(a.base).toBe(b.base);
    expect(a.room).toBe("living-room");
    expect(b.room).toBe("lounge");
    expect(a.tenure).toBe(0);
  });

  it("the call and the settle that applies it draw nothing from any random stream", async () => {
    const t = await turn(66, "s9-s");
    let draws = 0;
    const orig = SeededRandom.prototype.next;
    SeededRandom.prototype.next = function (this: SeededRandom) { draws++; return orig.call(this); };
    try {
      t.sess.persist = () => {};
      draws = 0;
      t.sess.summonHouseguest({ id: t.near, messageId: "m1" });
      t.sess.summonHouseguest({ id: t.far, messageId: "m2" });
      settle(t.sess, "m1");
      expect(draws).toBe(0);
    } finally { SeededRandom.prototype.next = orig; }
  });

  it("with no opt-in the call changes nothing at all (the engine export is identical)", async () => {
    const run = async (call: boolean) => {
      const { mcp, sess } = await start(67, "s9-q");
      await mcp.callTool("noteMessage", { messageId: "m1" });
      const [n] = sess.house.npcs.map((x: any) => x.id);
      if (call) expect(sess.summonHouseguest({ id: n, messageId: "m1" })).toBeNull();
      return createHash("sha256").update(JSON.stringify(sess.snapshot())).digest("hex");
    };
    expect(await run(true)).toBe(await run(false));
  });

  it("the tool is reachable through the player channel and refuses a bad request", async () => {
    const { mcp, sess } = await turn(68, "s9-r");
    const [n] = sess.house.npcs.map((x: any) => x.id);
    const ok = await mcp.callTool("summonHouseguest", { id: n, messageId: "m1" });
    expect(JSON.stringify(ok)).not.toContain("refused");
    await expect(mcp.callTool("summonHouseguest", { id: 5 })).rejects.toThrow(/"id"/);
    await expect(mcp.callTool("summonHouseguest", { id: n })).rejects.toThrow(/"messageId"/);
  });
});
