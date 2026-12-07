import { describe as describe0, it, expect, beforeEach } from "vitest";
import { GameSessionRegistry } from "../../src/composition/registry";
import { composeRuntime } from "../../src/composition/runtime";
import { FakeClock } from "../../src/adapters/time/FakeClock";

/** S4: every test of this file runs twice, with the minute map off (the old per-tick re-seat) and on (production's setting). `MODE` is read by `start`. */
let MODE = false;
const describe = (name: string, f: () => void): void => { for (const mode of [false, true]) describe0(`${name} [minute map ${mode ? "on" : "off"}]`, () => { beforeEach(() => { MODE = mode; }); f(); }); };

/** World first S1 review fixes (REVIEW-N): the reviewer's sequences, and a property test that interleaves the dangerous operations. */
async function start(seed: number, user: string) {
  const reg = composeRuntime({ clock: new FakeClock(), seed }).registry as GameSessionRegistry;
  const mcp = reg.resolver()("player", user);
  await mcp.callTool("createCharacter", { playerName: "The Player", seed, archetype: "floater" });
  (reg.sandboxFor(user).session as any).setMinuteMapEnabled(MODE); // S4: the file runs in both modes: the old per-tick re-seat (off) and the minute map (on)
  const sess = reg.sandboxFor(user).session as any;
  return { mcp, sess };
}
function openCeremony(sess: any): void {
  sess.live.pending = undefined; sess.live.competition = undefined; sess.live.ceremony = undefined; sess.live.champagneCircle = undefined; sess.live.finished = false;
  sess.ceremonyBeat = "nominations"; sess.ceremonyHeld = null;
}
/** No whole-house event in session (the game starts inside the premiere entrances, where the board lists everyone as present). */
function calm(sess: any): void {
  sess.live.premiereEntrance = undefined; sess.live.champagneCircle = undefined; sess.live.pending = undefined; sess.live.competition = undefined; sess.live.ceremony = undefined; sess.ceremonyBeat = null;
  sess.ceremonyHeld = null; for (const [id, room] of sess.presenceBase ?? []) if (sess.presence.has(id)) sess.presence.set(id, room); // main's game start gathers the champagne circle: let everyone go back to where the house had them
}
const cause = { category: "show-pacing", source: "test" } as const;
/** ORW-1444: the tick's planned walks into or out of the player's room are held like any engine move, and so is a bedtime walk the tick after the settle has just queued; the tests about OTHER held moves look past them. */
const notPlanWalk = (sess: any): any[] => sess.deferredRoomMoves.filter((d: any) => d.cause.source !== "plan-walk" && !(d.cause.source === "bedtime" && d.age === undefined));
const open = (m: string) => ({ messageId: m, worldFirst: true });

async function scatter(wf: boolean, user: string) {
  const { mcp, sess } = await start(35, user);
  await mcp.callTool("noteMessage", { messageId: "warm" });
  await mcp.callTool("noteMessage", wf ? open("m1") : { messageId: "m1" });
  const me = sess.house.player.id; const npcs = sess.house.npcs.map((n: any) => n.id);
  sess.presence.set(me, "living-room"); sess.presenceBase?.set(me, "living-room");
  openCeremony(sess); sess.gatherForCeremony(true);
  if (wf) sess.settleWorld(open("m1"));
  const out: number[] = [];
  for (let i = 0; i < 4; i++) { sess.presenceTick(); out.push(npcs.filter((id: string) => sess.presence.get(id) !== "living-room").length); }
  return { out, sess, mcp, npcs, me };
}

describe("review fixes", () => {
  it("HIGH-1: a seated ceremony keeps its people across off-screen ticks, with the opt-in as without", async () => {
    const off = await scatter(false, "r1-off");
    const on = await scatter(true, "r1-on");
    expect(on.out).toEqual(off.out);
    expect(on.sess.deferredRoomMoves.length).toBe(0);
    await on.mcp.callTool("noteMessage", open("m2"));
    const v = on.sess.settleWorld(open("m2"));
    expect(on.sess.turnFacts({ snapshotId: v.snapshotId }).mustVoice.filter((m: any) => m.kind === "arrival")).toEqual([]);
  });

  async function queued(seed: number, user: string, source = "approach") {
    const { mcp, sess } = await start(seed, user);
    await mcp.callTool("noteMessage", { messageId: "warm" });
    await mcp.callTool("noteMessage", open("m1"));
    calm(sess);
    const me = sess.house.player.id as string;
    const pr = sess.presence.get(me);
    const w = sess.house.npcs.map((n: any) => n.id as string).find((id: string) => sess.presence.get(id) !== pr)!;
    sess.settleWorld(open("m1"));
    expect(sess.engineMoveNpc(w, pr, { category: "summoned", source })).toBe(false);
    return { mcp, sess, me, pr, w };
  }

  it("HIGH-2: a houseguest evicted while a move waited is never applied or reported", async () => {
    const { mcp, sess, w, pr } = await queued(32, "r2");
    const was = sess.presence.get(w);
    sess.live.evictionOrder = [...(sess.live.evictionOrder ?? []), w];
    await mcp.callTool("noteMessage", open("m2"));
    const v = sess.settleWorld(open("m2"));
    expect(sess.turnFacts({ snapshotId: v.snapshotId }).mustVoice.filter((m: any) => m.id === w)).toEqual([]);
    expect(sess.presence.get(w)).not.toBe(pr); // never written into the player's room
    expect(was).not.toBe(pr);
  });

  it("HIGH-3: a houseguest asleep by the next settle does not arrive", async () => {
    const { mcp, sess, w } = await queued(32, "r3");
    const orig = sess.awakeNow.bind(sess);
    sess.awakeNow = () => { const s = orig() ?? new Set(sess.presenceActive()); s.delete(w); return s; };
    await mcp.callTool("noteMessage", open("m2"));
    const v = sess.settleWorld(open("m2"));
    const f = sess.turnFacts({ snapshotId: v.snapshotId });
    expect(f.mustVoice.filter((m: any) => m.id === w)).toEqual([]);
    expect(f.asleep).toContain(w);
  });

  it("MEDIUM: a houseguest held in a talk by the tether is not walked in or out at the settle", async () => {
    const { mcp, sess, w } = await queued(32, "r3b", "scheme");
    sess.tetheredIds = () => new Set([w]);
    await mcp.callTool("noteMessage", open("m2"));
    const was = sess.presence.get(w);
    sess.settleWorld(open("m2"));
    const mine = sess.presence.get(sess.house.player.id);
    expect(sess.presence.get(w) === mine).toBe(was === mine); // ORW-1444: not walked into or out of the player's room (the minute step may still walk them between two other rooms)
  });

  it("MEDIUM: a waiting approach goes to where the player is NOW, and is dropped if the player is unreachable", async () => {
    const { mcp, sess, me, pr, w } = await queued(32, "r3c");
    const elsewhere = ["kitchen", "backyard", "bathroom"].find((r) => r !== pr && r !== sess.presence.get(w))!;
    sess.presence.set(me, elsewhere); sess.presenceBase?.set(me, elsewhere);
    await mcp.callTool("noteMessage", open("m2"));
    sess.presence.set(w, sess.deferredRoomMoves[0]?.from ?? sess.presence.get(w)); // the tick left them where they were
    const v = sess.settleWorld(open("m2"));
    expect(v.deferredApplied).toBeGreaterThanOrEqual(1);
    expect(sess.presence.get(w)).toBe(elsewhere);
  });

  it("MEDIUM: a move made by someone else since it was queued (the tick) is not overridden at the settle", async () => {
    const { mcp, sess, w } = await queued(32, "r3d", "scheme");
    const tickRoom = ["kitchen", "backyard", "bathroom", "bedroom-a"].find((r) => r !== sess.presence.get(w) && r !== sess.deferredRoomMoves[0].to)!;
    await mcp.callTool("noteMessage", open("m2"));
    sess.presence.set(w, tickRoom); // the off-screen tick moved them after the move was queued
    sess.settleWorld(open("m2"));
    expect(sess.presence.get(w)).toBe(tickRoom);
  });

  it("MEDIUM: the approach writes the society's base map at once, as it always did; only the player-facing map waits", async () => {
    const { mcp, sess } = await start(32, "r4");
    await mcp.callTool("noteMessage", { messageId: "warm" });
    await mcp.callTool("noteMessage", open("m1"));
    const me = sess.house.player.id; const pr = sess.presence.get(me);
    const w = sess.house.npcs.map((n: any) => n.id).find((id: string) => sess.presence.get(id) !== pr);
    calm(sess);
    sess.settleWorld(open("m1"));
    expect(sess.engineMoveNpc(w, pr, { category: "summoned", source: "approach" }, { base: true })).toBe(false);
    expect(sess.presenceBase.get(w)).toBe(pr);
    expect(sess.presence.get(w)).not.toBe(pr);
  });

  it("MEDIUM: a gather that finds a houseguest already seated supersedes their stale waiting move", async () => {
    const { mcp, sess } = await start(35, "r5");
    const me = sess.house.player.id;
    await mcp.callTool("noteMessage", { messageId: "warm" });
    await mcp.callTool("noteMessage", open("m1"));
    sess.presence.set(me, "living-room"); sess.presenceBase?.set(me, "living-room");
    const w = sess.house.npcs[0].id;
    sess.presence.set(w, "kitchen");
    calm(sess);
    sess.settleWorld(open("m1"));
    expect(sess.engineMoveNpc(w, "living-room", cause)).toBe(false); // waits
    sess.presence.set(w, "living-room"); // the engine seats them some other way
    openCeremony(sess);
    sess.presence.set(me, "living-room");
    sess.gatherForCeremony(true);
    expect(sess.deferredRoomMoves.filter((d: any) => d.id === w)).toEqual([]);
  });

  it("MEDIUM: restore() of a save WITHOUT the world-first key clears every piece of the world-first memory; with the key it brings the opted-in turn's memory back (amended: a reload continues the same game)", async () => {
    const { mcp, sess, w } = await queued(32, "r6");
    expect(sess.deferredRoomMoves.length).toBe(1);
    const saved = JSON.parse(JSON.stringify(sess.snapshot()));
    expect(saved.worldFirst).toBeDefined();
    const before = { turn: sess.worldFirstTurn, frozen: JSON.stringify(sess.frozen), facts: JSON.stringify(sess.facts), waiting: JSON.stringify(sess.deferredRoomMoves), shown: JSON.stringify([...sess.shownHere]) };
    sess.restore(JSON.parse(JSON.stringify(saved)));
    expect({ turn: sess.worldFirstTurn, frozen: JSON.stringify(sess.frozen), facts: JSON.stringify(sess.facts), waiting: JSON.stringify(sess.deferredRoomMoves), shown: JSON.stringify([...sess.shownHere]) }).toEqual(before);
    delete saved.worldFirst;
    sess.restore(saved);
    expect(sess.deferredRoomMoves).toEqual([]);
    expect(sess.frozen).toBeNull();
    expect(sess.facts).toEqual([]);
    expect(sess.pendingProduction).toEqual([]);
    expect(sess.worldFirstTurn).toBeNull();
    void mcp; void w;
  });

  it("HIGH (second pass): an approach that asks a question is applied by the next settle and reported; the asker is in the player's room when the question shows", async () => {
    const { mcp, sess } = await start(32, "r8");
    await mcp.callTool("noteMessage", { messageId: "warm" });
    await mcp.callTool("noteMessage", open("m1"));
    calm(sess); sess.live.playedGame = true;
    const me = sess.house.player.id; const pr = sess.presence.get(me);
    const w = sess.house.npcs.map((n: any) => n.id).find((id: string) => sess.presence.get(id) !== pr);
    sess.settleWorld(open("m1"));
    sess.noteApproach(w, "bond", false, "Got a minute?");
    expect(sess.deferredRoomMoves.map((d: any) => d.cause.source)).toEqual(["approach"]);
    expect(sess.tetheredIds().has(w)).toBe(true); // the question ties the asker to the talk
    await mcp.callTool("noteMessage", open("m2"));
    sess.presence.set(w, sess.deferredRoomMoves[0]?.from ?? sess.presence.get(w)); // the tick left them where they were
    const v = sess.settleWorld(open("m2"));
    expect(sess.presence.get(w)).toBe(sess.presence.get(me));
    expect(sess.turnFacts({ snapshotId: v.snapshotId }).mustVoice).toContainEqual({ id: w, kind: "arrival" });
    expect(sess.live.approachAsked?.[w]).toBeDefined();
  });

  it("MEDIUM (second pass): an engine move that brings back someone the reply showed leaving is a new arrival to voice", async () => {
    const { mcp, sess } = await start(33, "r9");
    const me = sess.house.player.id;
    await mcp.callTool("noteMessage", { messageId: "warm" });
    await mcp.callTool("noteMessage", open("m1"));
    calm(sess);
    sess.presence.set(me, "living-room"); sess.presenceBase?.set(me, "living-room");
    const pr = "living-room";
    const w = sess.house.npcs[0].id; sess.presence.set(w, pr);
    sess.settleWorld(open("m1"));
    const other = "kitchen";
    const mv = sess.recordHouseguestMove(w, other); expect(mv.status, JSON.stringify({ reason: mv.reason, other, pr, here: sess.presence.get(w) })).not.toBe("illegal"); // the narrator moves them out and the reply voices it
    expect(sess.presence.get(w)).toBe(other);
    expect(sess.engineMoveNpc(w, pr, cause)).toBe(false); // coming back is NEW to the player: it waits
    await mcp.callTool("noteMessage", open("m2"));
    sess.presence.set(w, other);
    const v = sess.settleWorld(open("m2"));
    expect(sess.turnFacts({ snapshotId: v.snapshotId }).mustVoice).toContainEqual({ id: w, kind: "arrival" });
  });

  it("property: with ticks, evictions, sleep, ceremonies, player moves, approaches, narrator moves, un-opted messages, settles and restores interleaved, reports are true and the snapshot is the board", async () => {
    const { mcp, sess } = await start(37, "r7");
    await mcp.callTool("noteMessage", { messageId: "warm" });
    sess.live.playedGame = true;
    const me = sess.house.player.id as string;
    const npcs = sess.house.npcs.map((n: any) => n.id as string);
    const rooms = ["kitchen", "backyard", "living-room", "bathroom", "bedroom-a", "bedroom-b"];
    let seedN = 777;
    const rnd = (n: number) => { seedN = (seedN * 1103515245 + 12345) & 0x7fffffff; return seedN % n; };
    const sleepers = new Set<string>();
    const origAwake = sess.awakeNow.bind(sess);
    sess.awakeNow = () => { const s = origAwake() ?? new Set(sess.presenceActive()); for (const x of sleepers) s.delete(x); return s; };
    let msg = 0;
    const settle = async (opt: boolean) => {
      msg++;
      await mcp.callTool("noteMessage", opt ? open(`p${msg}`) : { messageId: `p${msg}` });
      if (!opt) { expect(sess.deferredRoomMoves).toEqual([]); expect(sess.frozen).toBeNull(); return; }
      const before = new Map<string, string>(npcs.map((id: string) => [id, sess.presence.get(id)] as const));
      const v = sess.settleWorld(open(`p${msg}`));
      const f = sess.turnFacts({ snapshotId: v.snapshotId });
      const evicted = new Set(sess.live.evictionOrder ?? []);
      const reported = f.mustVoice.filter((m: any) => m.kind !== "production");
      expect(new Set(reported.map((m: any) => m.id)).size).toBe(reported.length); // nothing reported twice
      for (const m of reported) {
        expect(evicted.has(m.id)).toBe(false);
        expect(sleepers.has(m.id)).toBe(false);
        const now = sess.presence.get(m.id), was = before.get(m.id);
        if (m.kind === "arrival") { expect(now).toBe(f.room); expect(was).not.toBe(f.room); }
        else { expect(was).toBe(f.room); expect(now).not.toBe(f.room); }
      }
      if (MODE) expect(v.deferredApplied).toBeLessThanOrEqual(reported.length); // with the minute map on the minute step's own moves are reported too (they are not waiting moves)
      else expect(v.deferredApplied).toBe(reported.length);
      // ORW-1421 (re-pinned): a settle no longer empties the queue. What is left is a move that lost a rule that can pass again, held and retried (age 1..3), never one that waited past the bound.
      for (const d of notPlanWalk(sess)) { expect(d.age).toBeGreaterThanOrEqual(1); expect(d.age).toBeLessThanOrEqual(3); }
      // the snapshot is the board: here plus the sleepers in the player's room equal the awake and asleep members of whereabouts().present
      const w = sess.whereabouts();
      const present = new Set<string>(w.present.map((p: any) => p.id));
      if (sess.houseEventInSession() !== null) expect(new Set([...f.here, ...f.asleep])).toEqual(present);
      else expect(new Set(f.here)).toEqual(present);
    };
    await settle(true);
    let applied = 0;
    for (let i = 0; i < 500; i++) {
      for (let k = 0, n = 1 + rnd(5); k < n; k++) {
        const op = rnd(16);
        const id = npcs[rnd(npcs.length)]!;
        if (op <= 2) sess.engineMoveNpc(id, rooms[rnd(rooms.length)]!, cause);
        else if (op === 3) sess.presenceTick();
        else if (op === 4 && (sess.live.evictionOrder ?? []).length < 3) sess.live.evictionOrder = [...(sess.live.evictionOrder ?? []), id];
        else if (op === 5) { if (sleepers.has(id)) sleepers.delete(id); else sleepers.add(id); }
        else if (op === 6) { openCeremony(sess); sess.gatherForCeremony(true); }
        else if (op === 7) { sess.ceremonyBeat = null; sess.ceremonyHeld = null; }
        else if (op === 8) await settle(false);
        else if (op === 9 && rnd(6) === 0) { { const keyless = JSON.parse(JSON.stringify(sess.snapshot())); delete keyless.worldFirst; sess.restore(keyless); expect(sess.deferredRoomMoves).toEqual([]); } expect(sess.frozen).toBeNull(); sess.live.playedGame = true; }
        else if (op === 10) { const r = rooms[rnd(rooms.length)]!; if (!sess.houseEventInSession()) { sess.presence.set(me, r); sess.presenceBase?.set(me, r); } } // the player walks
        else if (op === 11) sess.noteApproach(id, "bond", false, undefined); // an approach without a question
        else if (op === 12) sess.noteApproach(id, "bond", false, `q${i}`); // an approach with one
        else if (op === 13) { try { sess.recordHouseguestMove(id, rooms[rnd(rooms.length)]!); } catch { /* an illegal narrated move is refused */ } } // a narrator tool move
      }
      await settle(true);
      applied += sess.settledViews[sess.settledViews.length - 1].view.deferredApplied;
    }
    expect(applied).toBeGreaterThan(0); // the generator really produced waiting moves that were applied
  });
});

describe("witnessing follows what the player saw (a held-back arrival is not yet a witness)", () => {
  it("an approach waits: the scene that turn lacks the asker; after the next settle applies the arrival, a scene lists them", () => {
    const reg = new GameSessionRegistry();
    const sb = reg.sandboxFor("wit"); const sess = sb.session as any; sess.setMinuteMapEnabled(MODE);
    sess.createCharacter({ playerName: "The Player", seed: 32 });
    const me = sess.house.player.id as string;
    sess.noteMessage({ messageId: "warm" });
    calm(sess); sess.live.playedGame = true;
    sess.presence.set(me, "living-room"); sess.presenceBase?.set(me, "living-room");
    const w = sess.house.npcs[0].id as string;
    sess.presence.set(w, "kitchen"); sess.presenceBase?.set(w, "kitchen");
    sess.noteMessage({ messageId: "m1", worldFirst: true });
    sess.presence.set(w, "kitchen"); sess.settleWorld(open("m1"));
    sess.noteApproach(w, "bond", false, "Got a minute?");
    expect(sess.deferredRoomMoves.map((d: any) => d.cause.source)).toEqual(["approach"]);
    const witnesses = (content: string): string[] => (sb.engine.events.queryAll().filter((e: any) => e.content === content).pop()?.witnessSet ?? []) as string[];
    sb.commands.recordInteraction({ initiator: me, witnessSet: [me, w], content: "scene while the asker is on the way", kind: "strategy" } as any);
    expect(witnesses("scene while the asker is on the way")).not.toContain(w);
    sess.noteMessage({ messageId: "m2", worldFirst: true });
    sess.presence.set(w, "kitchen"); // the tick left them where they were
    sess.settleWorld(open("m2"));
    expect(sess.presence.get(w)).toBe("living-room");
    sb.commands.recordInteraction({ initiator: me, witnessSet: [me, w], content: "scene after the arrival was shown", kind: "strategy" } as any);
    expect(witnesses("scene after the arrival was shown")).toContain(w);
  });
});

describe0("the base map follows the same rule as without the opt-in while nothing is held back (minute map off: the society claim holds only with the old re-seat, the lead's decision on S4: one house, one map)", () => {
  it("property: twin runs (opted in vs not) over random ticks, ceremonies that seat the player, sleep and moves away from the player's room keep identical base maps; the comparison stops at the first held-back move", async () => {
    let compared = 0;
    for (let seq = 0; seq < 6; seq++) {
      const seed = 60 + seq;
      const twin = async (wf: boolean) => { const reg = composeRuntime({ clock: new FakeClock(), seed }).registry as GameSessionRegistry; const mcp = reg.resolver()("player", `twin-${seq}`); await mcp.callTool("createCharacter", { playerName: "The Player", seed, archetype: "floater" }); const sess = reg.sandboxFor(`twin-${seq}`).session as any; sess.setMinuteMapEnabled(false); sess.live.playedGame = true; return { mcp, sess, wf }; };
      const [off, on] = [await twin(false), await twin(true)];
      let r = seq * 7919 + 13;
      const rnd = (n: number) => { r = (r * 1103515245 + 12345) & 0x7fffffff; return r % n; };
      let held = false;
      for (let step = 1; step <= 25; step++) {
        const op = rnd(6);
        const snapR = r;
        for (const t of [off, on]) {
          r = snapR; // both twins draw the same choices
          const s = t.sess; const me = s.house.player.id as string;
          const id = s.house.npcs[rnd(s.house.npcs.length)].id as string;
          if (op === 0) s.presenceTick();
          else if (op === 1) { s.presence.set(me, "kitchen"); s.presenceBase?.set(me, "kitchen"); openCeremony(s); s.gatherForCeremony(true); } // seats the player too: applied at once
          else if (op === 2) { s.ceremonyBeat = null; s.ceremonyHeld = null; }
          else if (op === 3) { const mine = s.presence.get(me); const here = s.presence.get(id); const to = ["backyard", "bathroom", "bedroom-b"].find((x) => x !== mine && x !== here)!; if (here !== mine && !s.houseEventInSession()) t.sess.engineMoveNpc(id, to, cause); }
          await t.mcp.callTool("noteMessage", t.wf ? open(`s${step}`) : { messageId: `s${step}` });
          if (t.wf) { s.settleWorld(open(`s${step}`)); if (s.deferredRoomMoves.length > 0) held = true; }
        }
        if (on.sess.deferredRoomMoves.length > 0 || on.sess.deferredMoveStats().queued > 0) held = true; // a held plan walk can be queued and applied inside one settle (ORW-1444 with ORW-1421's ledger): the ledger still says a move was held back
        if (held) break;
        expect(JSON.stringify([...on.sess.presenceBase]), `seq ${seq} step ${step}: base map`).toBe(JSON.stringify([...off.sess.presenceBase]));
        compared++;
      }
    }
    expect(compared).toBeGreaterThan(20);
  });
});

describe("a dropped approach clears everything it set up (through noteMessage then settleWorld)", () => {
  async function approachTurn(user: string, falls: boolean) {
    const reg = composeRuntime({ clock: new FakeClock(), seed: 33 }).registry as GameSessionRegistry;
    const mcp = reg.resolver()("player", user);
    await mcp.callTool("createCharacter", { playerName: "The Player", seed: 33, archetype: "floater" });
    const sess = reg.sandboxFor(user).session as any; sess.setMinuteMapEnabled(MODE);
    const me = sess.house.player.id as string;
    await mcp.callTool("noteMessage", { messageId: "warm" });
    calm(sess); sess.live.playedGame = true; sess.desireClockEnabled = true;
    sess.presence.set(me, "living-room"); sess.presenceBase?.set(me, "living-room");
    const w = sess.house.npcs[0].id as string;
    sess.presence.set(w, "kitchen"); sess.presenceBase?.set(w, "kitchen");
    await mcp.callTool("noteMessage", open("m1"));
    sess.presence.set(w, "kitchen");
    sess.settleWorld(open("m1"));
    sess.desireApproach = () => ({ npc: w, desire: "bond", capped: false, q: "Got a minute?" }); // the desire clock picks them on the next message
    await mcp.callTool("noteMessage", open("m2"));
    expect(sess.live.interruption?.npc).toBe(w);
    expect(sess.live.approachAsked?.[w]).toBeDefined();
    expect(notPlanWalk(sess).map((d: any) => d.cause.source)).toEqual(["approach"]);
    sess.presence.set(w, "kitchen"); // this message's tick left them where they were
    if (falls) { const orig = sess.awakeNow.bind(sess); sess.awakeNow = () => { const x = orig() ?? new Set(sess.presenceActive()); x.delete(w); return x; }; }
    const v = sess.settleWorld(open("m2"));
    return { sess, w, me, v };
  }
  it("the houseguest fell asleep: no interruption, no question, no arrival", async () => {
    const { sess, w, v } = await approachTurn("drop1", true);
    expect(sess.live.interruption).toBeUndefined();
    expect(sess.live.approachAsked?.[w]?.withdrawn).toBe(true); // ORW-1488: kept (never un-asked) and marked withdrawn, not answered
    expect(sess.turnFacts({ snapshotId: v.snapshotId }).mustVoice.filter((m: any) => m.id === w)).toEqual([]);
  });
  it("applied: the interruption and the question stay and the arrival is reported", async () => {
    const { sess, w, me, v } = await approachTurn("drop2", false);
    expect(sess.presence.get(w)).toBe(sess.presence.get(me));
    expect(sess.live.interruption?.npc).toBe(w);
    expect(sess.live.approachAsked?.[w]).toBeDefined();
    expect(sess.turnFacts({ snapshotId: v.snapshotId }).mustVoice).toContainEqual({ id: w, kind: "arrival" });
  });
});
