import { describe, it, expect } from "vitest";
import { readFileSync, mkdtempSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { FileSaveStore } from "../../src/adapters/engine/FileSaveStore";
import { GameSessionRegistry } from "../../src/composition/registry";
import { composeRuntime } from "../../src/composition/runtime";
import { FakeClock } from "../../src/adapters/time/FakeClock";
import { MOVE_CATEGORIES, renderableCues } from "../../src/engine/roomEvents";
import { SOCIETY_TICK_MINUTES, WORLD_FIRST_ROOM_RATE } from "../../src/engine/presenceConstants";
import { drive } from "../support/passiveDrive";

/**
 * World first, slice S4 (ORW-1247 / TC-2.3): houseguests move on game minutes, not per tick.
 * With the setting on the player-facing map moves only in `presenceStepForMinutes` (called by `settleWorld`); the off-screen tick keeps its base pass and shared stream.
 */
async function start(seed: number, user: string) {
  const reg = composeRuntime({ clock: new FakeClock(), seed }).registry as GameSessionRegistry;
  const mcp = reg.resolver()("player", user);
  await mcp.callTool("createCharacter", { playerName: "Wren Alder", seed, archetype: "floater" });
  const sb = reg.sandboxFor(user) as any;
    await mcp.callTool("advanceGame", {}); // the premiere's opening toast holds the whole house in the living room until the first advance
  return { mcp, sess: sb.session as any, sb };
}
const occ = (sess: any): string => JSON.stringify([...sess.presence].sort());
const src = readFileSync(new URL("../../src/adapters/engine/GameSessionAdapter.ts", import.meta.url), "utf8");
/** The text of one method of the adapter (from its signature line to the next method at the same indent). */
function body(name: string): string {
  const i = src.search(new RegExp(`\\n  (private )?${name}\\(`));
  expect(i, `method ${name} exists`).toBeGreaterThan(0);
  const j = src.indexOf("\n  }\n", i);
  return src.slice(i, j);
}

describe("the minute step (TC-2.3 crit 1)", () => {
  it("the society tick no longer re-seats the player-facing map when a message opted in", async () => {
    const { mcp, sess } = await start(11, "s4-tick");
        await mcp.callTool("noteMessage", { messageId: "m1", worldFirst: true });
    sess.settleWorld({ messageId: "m1", worldFirst: true });
    const before = occ(sess);
    const baseBefore = JSON.stringify([...sess.presenceBase].sort());
    for (let i = 0; i < 12; i++) sess.presenceTick();
    expect(occ(sess)).toBe(before);
    expect(JSON.stringify([...sess.presenceBase].sort())).not.toBe(baseBefore); // the society's own map still moves
  }, 120_000);

  it("zero minutes move nobody; the same minute rolls the same dice; the step needs an opted-in message", async () => {
    const a = await start(12, "s4-det"); // the same user in two registries: the same game
    const b = await start(12, "s4-det");
    for (const x of [a, b]) { await x.mcp.callTool("noteMessage", { messageId: "m1", worldFirst: true }); x.sess.settleWorld({ messageId: "m1", worldFirst: true }); }
    const start0 = occ(a.sess);
    expect(a.sess.presenceStepForMinutes(0, 1000)).toEqual([]);
    expect(occ(a.sess)).toBe(start0);
    let moves = 0;
    for (let k = 0; k < 400; k++) { const ra = a.sess.presenceStepForMinutes(90, 2000 + k * 90), rb = b.sess.presenceStepForMinutes(90, 2000 + k * 90); expect(ra).toEqual(rb); moves += ra.length; }
    expect(occ(a.sess)).toBe(occ(b.sess));
    expect(moves).toBeGreaterThan(5);
  }, 240_000);

  it("a longer span moves more people than a short one, scaled by the minutes", async () => {
    const count = async (minutes: number) => {
      const { mcp, sess } = await start(13, `s4-scale-${minutes}`);
      await mcp.callTool("noteMessage", { messageId: "m1", worldFirst: true }); sess.settleWorld({ messageId: "m1", worldFirst: true });
      let n = 0; for (let k = 0; k < 600; k++) n += sess.presenceStepForMinutes(minutes, 5000 + k * 7).length;
      return n;
    };
    const five = await count(5), ninety = await count(90);
    expect(ninety).toBeGreaterThan(five * 3);
  }, 240_000);

  it("every move of the step has a category and a public cue", async () => {
    const { mcp, sess } = await start(14, "s4-cat");
    await mcp.callTool("noteMessage", { messageId: "m1", worldFirst: true }); sess.settleWorld({ messageId: "m1", worldFirst: true });
    const n0 = sess.roomEventLog().length;
    let moved = 0; for (let k = 0; k < 200; k++) moved += sess.presenceStepForMinutes(90, 9000 + k * 90).length;
    const log = sess.roomEventLog();
    expect(moved).toBeGreaterThan(3);
    const closed = renderableCues(sess.live.houseTheme);
    for (const e of log.slice(Math.max(0, n0))) { expect(MOVE_CATEGORIES).toContain(e.category); expect(closed.has(e.cue)).toBe(true); }
    expect(SOCIETY_TICK_MINUTES).toBe(90);
  }, 240_000);
});

describe("the player's room (TC-2.3 crit 2, and the owners' number)", () => {
  /** An entrance or exit the owners' bound counts: started by the engine and perceived by the player. Not what the player asked for (summoned) and not production (a gather, the tour, bedtime). */
  const counted = (e: any): boolean => e.category !== "summoned" && e.category !== "show-pacing" && e.kind !== "production" && e.kind !== "summoned" && e.kind !== "bedtime";
  // ORW-985: one test per seed (each seed plays its own game and asserts on its own; three 864-message games in one test took ~120 s).
  it.each([21, 22, 31])("never more than two entrances or exits in ten messages, over three game days, on seed %i (strict: no allowance)", async (seed) => {
    const { max } = WORLD_FIRST_ROOM_RATE;
    { // 22 carries the sequence the review found (a walk-out or waiting move on top of an approach and a step move)
      const { mcp, sess } = await start(seed, `s4-cap-${seed}`);
      const me = sess.house.player.id as string;
      const changes: number[] = [];
      let last = new Map<string, string>(sess.presence);
      const why: string[] = [];
      for (let i = 0; i < 864; i++) {
        await mcp.callTool("noteMessage", { messageId: `d${i}`, worldFirst: true });
        sess.settleWorld({ messageId: `d${i}`, worldFirst: true });
        const room = sess.presence.get(me);
        const log = sess.roomEventLog() as any[];
        const now: string[] = [];
        for (const [id, r] of sess.presence as Map<string, string>) {
          if (id === me) continue;
          const was = last.get(id);
          if (was === r || (was !== room && r !== room)) continue;
          const ev = [...log].reverse().find((e) => e.id === id && e.to === r);
          if (!ev || counted(ev)) now.push(ev ? `${ev.category}/${ev.kind}` : "none"); // a move with no record counts too
        }
        changes.push(now.length); why.push(now.join(","));
        last = new Map(sess.presence);
        if (i % 24 === 23) { await drive(mcp, sess); last = new Map(sess.presence); }
      }
      let worst = 0;
      for (let i = 0; i + 10 <= changes.length; i++) {
        const w = changes.slice(i, i + 10).reduce((x, y) => x + y, 0);
        worst = Math.max(worst, w);
        expect(w, `seed ${seed} window ${i}: ${why.slice(i, i + 10).join(" ")}`).toBeLessThanOrEqual(max.moves);
      }
      expect(changes.reduce((x, y) => x + y, 0), `seed ${seed}: the player's room does change`).toBeGreaterThan(10);
      expect(worst).toBeGreaterThan(0);
    }
  }, 240_000);

  /** Puts a houseguest into the player's room as one of the engine's own moves, N messages ago, so the bound is full. */
  const fill = (sess: any, n: number) => { sess.worldFirstMsgNo = Math.max(sess.worldFirstMsgNo, 1); sess.playerRoomTouches = Array.from({ length: n }, () => sess.worldFirstMsgNo); };
  it("production and what the player asked for are not counted and never held back; an optional entrance is held through the waiting path", async () => {
    const { mcp, sess } = await start(41, "s4-count");
    await mcp.callTool("noteMessage", { messageId: "m1", worldFirst: true });
    const me = sess.house.player.id as string;
    sess.live.premiereEntrance = undefined; sess.live.champagneCircle = undefined; sess.live.pending = undefined; sess.live.competition = undefined; sess.live.ceremony = undefined; sess.ceremonyBeat = null;
    const [a, b, c] = sess.house.npcs.map((n: any) => n.id as string);
    const pr = sess.presence.get(me);
    const elsewhere = pr === "kitchen" ? "backyard" : "kitchen";
    for (const x of [a, b, c]) sess.presence.set(x, elsewhere);
    sess.settleWorld({ messageId: "m1", worldFirst: true });
    fill(sess, WORLD_FIRST_ROOM_RATE.max.moves); // the bound is full
    expect(sess.playerRoomHasRoom()).toBe(false);
    // production: a gather, bedtime, a summons - applied after the freeze as waiting moves are, but never held for the rate
    expect(sess.holdsForRoomRate(a, pr, { category: "show-pacing", source: "ceremony-gather" })).toBe(false);
    expect(sess.holdsForRoomRate(a, pr, { category: "routine-personality", source: "tour" })).toBe(false);
    expect(sess.holdsForRoomRate(a, pr, { category: "summoned", source: "minute-step" })).toBe(false);
    // an optional entrance (the engine's own, routine) is held: it waits, the houseguest stays where they are
    expect(sess.engineMoveNpc(b, pr, { category: "routine-personality", source: "walk-in" })).toBe(false);
    expect(sess.presence.get(b)).toBe(elsewhere);
    expect(sess.deferredRoomMoves.some((d: any) => d.id === b)).toBe(true);
    // and so is an optional exit
    sess.presence.set(c, pr);
    expect(sess.engineMoveNpc(c, elsewhere, { category: "scheme", source: "walk-in" })).toBe(false);
    expect(sess.presence.get(c)).toBe(pr);
    // before any freeze the held move is queued too, never dropped
    sess.frozen = null; sess.deferredRoomMoves = [];
    expect(sess.engineMoveNpc(b, pr, { category: "routine-personality", source: "walk-in" })).toBe(false);
    expect(sess.deferredRoomMoves.some((d: any) => d.id === b && d.queuedAt === "unfrozen")).toBe(true);
    // a settle while the bound is still full keeps the waiting moves waiting (not applied, not lost); once the ten messages have passed they apply
    await mcp.callTool("noteMessage", { messageId: "m2", worldFirst: true });
    sess.playerRoomTouches = [sess.worldFirstMsgNo, sess.worldFirstMsgNo];
    const v = sess.settleWorld({ messageId: "m2", worldFirst: true });
    expect(v.deferredApplied).toBe(0);
    expect(sess.presence.get(b)).toBe(elsewhere);
    expect(sess.deferredRoomMoves.some((d: any) => d.id === b)).toBe(true);
    for (let k = 3; k <= 14; k++) { await mcp.callTool("noteMessage", { messageId: `m${k}`, worldFirst: true }); sess.settleWorld({ messageId: `m${k}`, worldFirst: true }); }
    expect(sess.deferredRoomMoves.some((d: any) => d.id === b)).toBe(false); // applied or superseded once there was room again
  }, 240_000);
});

describe("a waiting move's commit survives the minute step (review M)", () => {
  it("when the step moves someone in the same settle as a waiting move, the settle still commits (the extra off-screen tick is not dropped)", async () => {
    let found = 0;
    for (const seed of [11, 12, 13, 14, 15, 16]) {
      const { mcp, sess } = await start(seed, `s4-commit-${seed}`);
      const me = sess.house.player.id as string;
      let commits = 0, sides = 0;
      for (let i = 0; i < 160 && found < 3; i++) {
        await mcp.callTool("noteMessage", { messageId: `c${i}`, worldFirst: true });
        const pr = sess.presence.get(me);
        const w = sess.house.npcs.map((n: any) => n.id as string).find((x: string) => sess.presence.get(x) !== pr && sess.presence.get(x) !== undefined);
        const moveBefore = i > 0 && w !== undefined;
        sess.settleWorld({ messageId: `c${i}`, worldFirst: true }); // freezes
        if (moveBefore) sess.engineMoveNpc(w, pr, { category: "routine-personality", source: "walk-in" }); // waits for the next settle
        await mcp.callTool("noteMessage", { messageId: `c${i}b`, worldFirst: true });
        const orig = { persist: sess.persist.bind(sess), side: sess.sideSave.bind(sess) };
        commits = 0; sides = 0; sess.persist = () => { commits++; orig.persist(); }; sess.sideSave = () => { sides++; orig.side(); };
        const waiting = sess.deferredRoomMoves.length;
        let stepMoves = 0; const step0 = sess.presenceStepForMinutes.bind(sess); sess.presenceStepForMinutes = (...a: any[]) => { const r = step0(...a); stepMoves += r.length; return r; };
        const v = sess.settleWorld({ messageId: `c${i}b`, worldFirst: true });
        delete sess.presenceStepForMinutes; sess.persist = orig.persist; sess.sideSave = orig.side;
        if (waiting > 0 && v.deferredApplied > 0 && stepMoves > 0) { expect(commits, `seed ${seed} message ${i}: a waiting move was applied, so the settle commits`).toBeGreaterThan(0); found++; }
      }
      void sides;
    }
    expect(found, "a settle with both a waiting move and a step move was reached").toBeGreaterThan(0);
  }, 600_000);
});

describe("the minute step's memory survives a save and reload (review H1)", () => {
  it("restore tolerates a worldFirst key with any field missing (a save from an earlier build); a key without a turn marker is no opted-in turn in progress; unknown fields are ignored", async () => {
    const dir = mkdtempSync(join(tmpdir(), "orwell-s4h3-"));
    const a = await mk(25, "u", dir);
    await a.mcp.callTool("createCharacter", { playerName: "Wren Alder", seed: 25, archetype: "floater" });
    await a.mcp.callTool("noteMessage", { messageId: "warm" });
    for (let i = 0; i < 20; i++) { await a.mcp.callTool("noteMessage", { messageId: `t${i}`, worldFirst: true }); a.sess().settleWorld({ messageId: `t${i}`, worldFirst: true }); }
    const s = a.sess();
    const whole = JSON.parse(JSON.stringify(s.snapshot()));
    expect(whole.worldFirst.turn).toBe("t19");
    const keyless = JSON.parse(JSON.stringify(whole)); delete keyless.worldFirst;
    for (const field of Object.keys(whole.worldFirst)) {
      const hand = JSON.parse(JSON.stringify(whole)); delete hand.worldFirst[field]; hand.worldFirst.unknownExtra = { x: 1 };
      expect(() => s.restore(hand), `field ${field} missing`).not.toThrow();
      expect(Array.isArray(s.facts) && Array.isArray(s.settledViews) && s.shownHere instanceof Set, `field ${field} missing: defaults`).toBe(true);
      if (field === "turn") { expect(s.worldFirstTurn).toBeNull(); expect(s.frozen).toBeNull(); expect(s.facts).toEqual([]); expect(s.settledViews).toEqual([]); expect(s.deferredRoomMoves).toEqual([]); } // equals a keyless restore where the marker is concerned
      else expect(s.worldFirstTurn).toBe("t19");
    }
    s.restore(JSON.parse(JSON.stringify(keyless)));
    expect({ t: s.worldFirstTurn, f: s.frozen, n: s.worldFirstMsgNo, c: s.facts }).toEqual({ t: null, f: null, n: 0, c: [] });
    s.restore({ ...JSON.parse(JSON.stringify(whole)), worldFirst: {} }); // an empty key
    expect({ t: s.worldFirstTurn, n: s.worldFirstMsgNo, l: s.lastStepAbsMinute, c: s.playerRoomTouches }).toEqual({ t: null, n: 0, l: null, c: [] });
  }, 240_000);

  it("the step's counters are saved once the session has ever opted in: opted messages, a plain message, a save and reload, then opted messages behave exactly as without the reload", async () => {
    const play = async (reload: boolean) => {
      const dir = mkdtempSync(join(tmpdir(), "orwell-s4h4-"));
      let a = await mk(24, "u", dir);
      await a.mcp.callTool("createCharacter", { playerName: "Wren Alder", seed: 24, archetype: "floater" });
      await a.mcp.callTool("noteMessage", { messageId: "warm" });
      const opted = async (from: number, to: number) => { for (let i = from; i < to; i++) { await a.mcp.callTool("noteMessage", { messageId: `o${i}`, worldFirst: true }); a.sess().settleWorld({ messageId: `o${i}`, worldFirst: true }); } };
      await opted(0, 24);
      a.sess().playerRoomTouches = [a.sess().worldFirstMsgNo - 1, a.sess().worldFirstMsgNo]; // the bound is full
      await a.mcp.callTool("noteMessage", { messageId: "plain" });
      if (reload) a = await mk(24, "u", dir);
      await opted(24, 40);
      const s = a.sess();
      return JSON.stringify({ map: [...s.presence].sort(), base: [...s.presenceBase].sort(), n: s.worldFirstMsgNo, last: s.lastStepAbsMinute, touches: s.playerRoomTouches, log: s.roomEventLog() });
    };
    const direct = await play(false), reloaded = await play(true);
    expect(JSON.parse(direct).n).toBe(40);
    expect(reloaded).toBe(direct);
  }, 240_000);

  it("an opted-in turn, a save, a reload and then a message WITHOUT the opt-in gives the same map, waiting moves and room-event log as the same sequence without the reload", async () => {
    const play = async (reload: boolean) => {
      const dir = mkdtempSync(join(tmpdir(), "orwell-s4h2-"));
      let a = await mk(24, "u", dir);
      await a.mcp.callTool("createCharacter", { playerName: "Wren Alder", seed: 24, archetype: "floater" });
      await a.mcp.callTool("noteMessage", { messageId: "warm" });
      for (let i = 0; i < 30; i++) { await a.mcp.callTool("noteMessage", { messageId: `r${i}`, worldFirst: true }); a.sess().settleWorld({ messageId: `r${i}`, worldFirst: true }); }
      const s0 = a.sess(); const me = s0.house.player.id as string;
      const w = s0.house.npcs.map((n: any) => n.id as string).find((x: string) => s0.presence.get(x) !== s0.presence.get(me));
      s0.engineMoveNpc(w, s0.presence.get(me), { category: "routine-personality", source: "walk-in" }); // waits behind the freeze
      expect(s0.deferredRoomMoves.length).toBeGreaterThan(0);
      s0.sideSave?.();
      if (reload) a = await mk(24, "u", dir);
      await a.mcp.callTool("noteMessage", { messageId: "plain1" }); // no opt-in: the memory ends and the held move is released
      await a.mcp.callTool("noteMessage", { messageId: "plain2" });
      const s2 = a.sess();
      // (the game is reached through a tool call first, as a real resume does; reading the registry before any call would skip the clock's resume)
      return JSON.stringify({ moved: s2.presence.get(w) === s2.presence.get(me), map: [...s2.presence].sort(), base: [...s2.presenceBase].sort(), waiting: s2.deferredRoomMoves, frozen: s2.frozen, turn: s2.worldFirstTurn, log: s2.roomEventLog(), key: s2.snapshot().worldFirst ?? null });
    };
    const direct = await play(false), reloaded = await play(true);
    expect(JSON.parse(direct).key.turn).toBeUndefined(); // the per-turn memory ended; only the step counters remain in the key
    expect(reloaded).toBe(direct);
  }, 240_000);

  const mk = async (seed: number, user: string, dir: string) => {
    const rt = composeRuntime({ saveStore: new FileSaveStore(dir), clock: new FakeClock(), seed });
    const mcp = rt.registry.resolver()("player", user);
    return { rt, mcp, sess: () => (rt.registry.sandboxFor(user) as any).session as any };
  };
  it("the step's game minute, the opted-in message count and the entrances and exits of the player's room come back from the save; a setting-off save has none of them; an older save gives the fresh defaults", async () => {
    const dir = mkdtempSync(join(tmpdir(), "orwell-s4h1-"));
    const a = await mk(23, "s4-h1", dir);
    await a.mcp.callTool("createCharacter", { playerName: "Wren Alder", seed: 23, archetype: "floater" });
    await a.mcp.callTool("noteMessage", { messageId: "warm" });
    expect(JSON.stringify(a.sess().snapshot())).not.toContain('"worldFirst"'); // setting off: the save is as on main
    for (let i = 0; i < 40; i++) { await a.mcp.callTool("noteMessage", { messageId: `h${i}`, worldFirst: true }); a.sess().settleWorld({ messageId: `h${i}`, worldFirst: true }); }
    const s1 = a.sess();
    expect(s1.lastStepAbsMinute).not.toBeNull();
    s1.playerRoomTouches = [s1.worldFirstMsgNo - 1, s1.worldFirstMsgNo]; // the bound is full
    await a.mcp.callTool("noteMessage", { messageId: "h40", worldFirst: true }); s1.settleWorld({ messageId: "h40", worldFirst: true });
    const want = { last: s1.lastStepAbsMinute, n: s1.worldFirstMsgNo, touches: [...s1.playerRoomTouches], room: s1.playerRoomHasRoom(), log: JSON.stringify(s1.roomEventLog()) };
    expect(want.n).toBe(41);
    const b = await mk(23, "s4-h1", dir); // a restart: a fresh runtime and adapter resume from the durable save
    const s2 = b.sess();
    expect({ last: s2.lastStepAbsMinute, n: s2.worldFirstMsgNo, touches: [...s2.playerRoomTouches], room: s2.playerRoomHasRoom(), log: JSON.stringify(s2.roomEventLog()) }).toEqual(want);
    const old = JSON.parse(JSON.stringify(s2.snapshot())); delete old.worldFirst;
    s2.restore(old);
    expect({ last: s2.lastStepAbsMinute, n: s2.worldFirstMsgNo, touches: s2.playerRoomTouches }).toEqual({ last: null, n: 0, touches: [] });
  }, 240_000);
});

describe("the presence path reads game time (TC-2.3 crit 3)", () => {
  // The house tour's placement key is not S4's to change (another open pull request moves it to one fixed spot for the whole tour); the minute step returns nothing while the tour is open.
  it("no function on the presence path reads the message count", () => {
    for (const fn of ["presenceTick", "presenceStepForMinutes", "recordWeightedMoves"]) {
      const b = body(fn);
      expect(b, fn).not.toMatch(/seenMessageIds/);
      expect(b, fn).not.toMatch(/playerTurnNo/);
    }
  });
});
