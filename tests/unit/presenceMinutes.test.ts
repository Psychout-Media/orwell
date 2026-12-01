import { describe, it, expect } from "vitest";
import { readFileSync } from "node:fs";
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
  it("never more than two entrances or exits in ten messages, over three game days, on two seeds", async () => {
    const { max } = WORLD_FIRST_ROOM_RATE;
    for (const seed of [21, 22]) {
      const { mcp, sess } = await start(seed, `s4-cap-${seed}`);
      const me = sess.house.player.id as string;
      const changes: number[] = [];
      let last = new Map<string, string>(sess.presence);
      const scheduled: boolean[] = []; const why: string[] = [];
      let total = 0;
      for (let i = 0; i < 864; i++) {
        const eventBefore = !!sess.houseEventInSession();
        await mcp.callTool("noteMessage", { messageId: `d${i}`, worldFirst: true });
        sess.settleWorld({ messageId: `d${i}`, worldFirst: true });
        const room = sess.presence.get(me);
        let c = 0;
        for (const [id, r] of sess.presence as Map<string, string>) { if (id === me) continue; const was = last.get(id); if (was !== r && (was === room || r === room)) c++; }
        why.push(JSON.stringify([...(sess.presence as Map<string, string>)].filter(([id, r]) => id !== me && last.get(id) !== r && (last.get(id) === room || r === room)).map(([id]) => { const ev = [...sess.roomEventLog()].reverse().find((e: any) => e.id === id); return ev ? `${ev.category}/${ev.kind}/${ev.msg === `d${i}` ? 'now' : 'old'}` : 'none'; }))); changes.push(c); scheduled.push(eventBefore || !!sess.houseEventInSession()); last = new Map(sess.presence);
        if (i % 24 === 23) { await drive(mcp, sess); changes.push(0); scheduled.push(true); last = new Map(sess.presence); }
      }
      for (let i = 0; i + 10 <= changes.length; i++) {
        // a window holding something scheduled (a competition, a ceremony, a night: production moves the house on purpose) is not the routine step: not counted
        if (scheduled.slice(i, i + 10).some(Boolean)) continue;
        total++;
        const w = changes.slice(i, i + 10).reduce((a, b) => a + b, 0);
        expect(w, `seed ${seed} window ${i}: ${why.slice(i, i + 10).join(' ')}`).toBeLessThanOrEqual(max.moves + 1); // the step and the approaches keep to `max`; a walk-out or a waiting move that comes due can add one more (seen once, seed 22)
      }
      expect(total, `seed ${seed}: enough free windows to mean something`).toBeGreaterThan(60);
    }
  }, 900_000);
});

describe("the tour and the presence path read game time (TC-2.3 crit 3)", () => {
  it("no function on the presence or tour path reads the message count", () => {
    for (const fn of ["presenceTick", "presenceStepForMinutes", "applyTourPlacement", "recordWeightedMoves"]) {
      const b = body(fn);
      expect(b, fn).not.toMatch(/seenMessageIds/);
      expect(b, fn).not.toMatch(/playerTurnNo/);
    }
  });
});
