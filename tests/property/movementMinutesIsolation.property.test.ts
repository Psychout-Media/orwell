import { describe, it, expect, vi, beforeAll, afterAll } from "vitest";
import { createHash } from "node:crypto";
import { mkdtempSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { FileSaveStore } from "../../src/adapters/engine/FileSaveStore";
import "../support/pinFlagsOff";
import { composeRuntime } from "../../src/composition/runtime";
import { FakeClock } from "../../src/adapters/time/FakeClock";
import { endHeldNight } from "../support/heldNight";
import { SeededRandom } from "../../src/adapters/random/SeededRandom";
import { GameSessionRegistry } from "../../src/composition/registry";

// The played runs log tens of thousands of engine lines that nothing here reads (most of a 22 MB unit-suite log). console.error stays, so a failed save is still seen.
beforeAll(() => { for (const m of ["log", "info", "warn"] as const) vi.spyOn(console, m).mockImplementation(() => {}); });
afterAll(() => { vi.restoreAllMocks(); });

/** The real FileSaveStore (the reload reads these files back) with the disk flush stubbed out: nothing here survives a power cut, and the flush was ~90% of the wall time on a slow disk. */
const noFlush = async () => {};
const saveStore = (dir: string) => new FileSaveStore(dir, { fsyncMode: "background", syncFile: noFlush, syncDir: noFlush, syncFileSync: () => {}, syncDirSync: () => {} });

/**
 * World first, slice S4: a played game with the setting on. The player-facing map moves in the minute step on its own side stream (keyed on the seed and the absolute game minute); the shared seeded stream and the
 * society's base map are not touched by the step. `run` plays opted-in five-minute messages with an advance every 24 (so some settles cover a long span); it records, after every message, the base map and the shared
 * stream's position, a digest of the PLAYER-FACING map and a digest of the room-event log. `restartAt` saves after those messages and continues in a fresh runtime and a fresh adapter built from the save.
 */
async function run(seed: number, worldFirst: boolean, opts: { messages?: number; restartAt?: number[]; forgetStepMemory?: boolean } = {}) {
  const user = `s4-iso-${seed}`; // the same user in every arm (the shared stream is keyed on it)
  const dir = mkdtempSync(join(tmpdir(), "orwell-s4-"));
  const build = () => { const rt = composeRuntime({ saveStore: saveStore(dir), clock: new FakeClock(), seed }); return { rt, mcp: rt.registry.resolver()("player", user) }; };
  let { rt, mcp } = build();
  await mcp.callTool("createCharacter", { playerName: "Wren Alder", seed, archetype: "floater" });
  const cur = (): any => (rt.registry.sandboxFor(user) as any).session; // the sandbox can be rebuilt after a restore: always read the live session
  const trace: string[] = [];
  const maps: string[] = [];
  const logs: string[] = [];
  const beats: string[] = [];
  const touches: number[] = []; let lastTouches = "[]";
  const digest = (x: unknown) => createHash("sha256").update(JSON.stringify(x)).digest("hex").slice(0, 16);
  const stamp = (tag: string) => {
    trace.push(`${tag}|${JSON.stringify([...(cur().presenceBase ?? [])].sort())}|${(rt.orchestrator as any).rngFor(user).position()}`);
    maps.push(`${tag}|${digest([...(cur().presence ?? [])].sort())}`);
    logs.push(`${tag}|${digest(cur().roomEventLog())}`);
    const t = cur().playerRoomTouches as number[] | undefined; const key = JSON.stringify(t ?? []);
    if (tag.startsWith("m") && key !== lastTouches) touches.push(Number(tag.slice(1)));
    lastTouches = key;
  };
  const restart = async () => {
    ({ rt, mcp } = build()); // the boot preload resumes the user from the durable save
    if (opts.forgetStepMemory) { const x = cur(); x.lastStepAbsMinute = null; x.worldFirstMsgNo = 0; x.playerRoomTouches = []; } // the control arm: what a reload would give without the save of the step's memory
  };
  await mcp.callTool("noteMessage", { messageId: "warm" });
  for (let i = 0; i < (opts.messages ?? 864); i++) { // three game days of five-minute messages
    await mcp.callTool("noteMessage", { messageId: `d${i}`, ...(worldFirst ? { worldFirst: true } : {}) });
    if (worldFirst) cur().settleWorld({ messageId: `d${i}`, worldFirst: true });
    stamp(`m${i}`);
    if (opts.restartAt?.includes(i)) await restart();
    if (worldFirst && i % 24 === 11) { await mcp.callTool("hangOut", { maxMinutes: 120 }).catch(() => undefined); stamp(`h${i}`); if (opts.restartAt?.includes(i + 0.25)) await restart(); } // a hang-out: the next settle covers more than the message's five minutes
    if (i % 24 === 23) {
      const adv = (await mcp.callTool("advanceGame", {})) as any;
      if (adv?.event?.content) beats.push(`${adv.event.beat}::${adv.event.content}`);
      if (adv?.held) await endHeldNight((n, a) => mcp.callTool(n, a), `r-iso-${seed}`, undefined, { stopWhenDue: true });
      if (adv?.pending) { const sub = (await mcp.callTool("advanceGame", {}).catch(() => undefined)) as any; if (sub?.event?.content) beats.push(`${sub.event.beat}::${sub.event.content}`); }
      stamp(`a${i}`);
      if (opts.restartAt?.includes(i + 0.5)) await restart(); // right after an advance: the next settle covers the whole gap
    }
  }
  const hidden = (cur().record?.events?.() ?? []).filter((e: any) => e.hidden).map((e: any) => JSON.stringify(e));
  return { trace, maps, logs, beats, hidden, touches };
}

/** The uninterrupted setting-on game of a seed, played once per file and shared as the thing every other arm is compared with. */
const baselines = new Map<number, ReturnType<typeof run>>();
const baseline = (seed: number) => baselines.get(seed) ?? baselines.set(seed, run(seed, true, { messages: 432 })).get(seed)!;

async function twin(seed: number, worldFirst: boolean) {
  const reg = composeRuntime({ clock: new FakeClock(), seed }).registry as GameSessionRegistry;
  const mcp = reg.resolver()("player", `s4-twin-${seed}`); // the same user in both arms
  await mcp.callTool("createCharacter", { playerName: "Wren Alder", seed, archetype: "floater" });
  const sess = (reg.sandboxFor(`s4-twin-${seed}`) as any).session as any;
  await mcp.callTool("noteMessage", { messageId: "warm" });
  await mcp.callTool("advanceGame", {});
  await mcp.callTool("noteMessage", { messageId: "m1", ...(worldFirst ? { worldFirst: true } : {}) });
  if (worldFirst) sess.settleWorld({ messageId: "m1", worldFirst: true });
  return sess;
}

describe("world first: in the flags-off profile the society tick is identical with the setting on and off over 40 ticks (ORW-1247 S4)", () => {
  for (const seed of [12, 13, 14]) {
    it(`seed ${seed}: from the same state the society tick draws the same numbers from the shared stream and leaves the same base map, setting on or off`, async () => {
      const off = await twin(seed, false);
      const on = await twin(seed, true);
      expect(JSON.stringify([...on.presenceBase].sort())).toBe(JSON.stringify([...off.presenceBase].sort()));
      for (let k = 0; k < 40; k++) {
        const a = new SeededRandom(1000 + k), b = new SeededRandom(1000 + k);
        off.presenceTick(a);
        on.presenceTick(b);
        expect(b.position(), `tick ${k}: shared-stream draws`).toBe(a.position());
        expect(JSON.stringify([...on.presenceBase].sort()), `tick ${k}: base map`).toBe(JSON.stringify([...off.presenceBase].sort()));
        expect(on.presenceTickCount).toBe(off.presenceTickCount);
      }
    }, 120_000);
  }
});

/**
 * With the setting ON the game is REPRODUCIBLE: the same seed and the same player messages give the same player-facing map after every message and the same room-event log, twice; and a game that is saved
 * mid-hour (or right after an advance) and continued in a fresh adapter built from the save gives the same again. Divergence from the setting-off run is by design: there is one house and one map, so the
 * society's hour scenes follow the map the player sees (the lead's decision on S4 in the plan; the earlier "identical to setting off" claim is not made). What is pinned against the setting-off run is above:
 * one tick from the same state, the same draws from the shared stream and the same base map.
 */
describe("world first: with the setting on the game is reproducible, across a reload too (ORW-1247 S4, review H1)", () => {
  it("seed 31 and 22: the same run twice gives the same per-message map, base map, shared stream and full room-event log", async () => {
    for (const seed of [31, 22]) {
      const a = await baseline(seed);
      const b = await run(seed, true, { messages: 432 });
      expect(a.maps.some((m, i) => i > 0 && m.split("|")[1] !== a.maps[i - 1]!.split("|")[1])).toBe(true); // the map really moves
      expect(b.trace).toEqual(a.trace);
      expect(b.maps).toEqual(a.maps);
      expect(b.logs).toEqual(a.logs);
      expect(b.hidden).toEqual(a.hidden);
      expect(b.beats).toEqual(a.beats);
    }
  }, 1_800_000);

  /**
   * Restart points that BIND: right after a counted entrance or exit of the player's room (the bound's memory), right after an advance and right after a hang-out (the next settle covers more than five
   * minutes). The control arm forgets the step's memory at the restart (what a reload would give without the save) and must differ somewhere, so the test can fail; the real reload must match everywhere.
   */
  // Binding points: x.25 = right after a hang-out, x.5 = right after an advance, the rest just after a counted entrance or exit of the player's room (picked from the run). A real reload: a fresh runtime and adapter
  // from the durable save, which carries the step's memory and the per-turn memory of an opted-in turn. Both seeds, every point, the full room-event log (production gathers included).
  const points: Array<[number, number[]]> = [[22, [47.5, 71.5, 83.25, 119.5, 143.5]], [31, [83.25, 107.25, 119.5, 131, 143.5]]];
  for (const [seed, at] of points) {
    const control = seed === 22; // the seed whose binding points show the control arm diverging
    it(`seed ${seed}: a reload at binding points continues the same game (map, base map, shared stream, full room-event log)${control ? "; without the saved step memory it does not" : ""}`, async () => {
      const a = await baseline(seed);
      let controlDiffered = false;
      for (const p of [...at, ...a.touches.slice(0, 2)]) {
        const c = await run(seed, true, { messages: 432, restartAt: [p] });
        expect(c.maps, `restart at ${p}: map`).toEqual(a.maps);
        expect(c.logs, `restart at ${p}: full room-event log`).toEqual(a.logs);
        expect(c.trace, `restart at ${p}: base map and shared stream`).toEqual(a.trace);
        expect(c.beats).toEqual(a.beats);
        if (control && !controlDiffered) { // one divergence is the proof; further control games add nothing
          const ctl = await run(seed, true, { messages: 432, restartAt: [p], forgetStepMemory: true });
          controlDiffered = JSON.stringify(ctl.maps) !== JSON.stringify(a.maps) || JSON.stringify(ctl.logs) !== JSON.stringify(a.logs);
        }
      }
      if (control) expect(controlDiffered, "the control arm (no saved step memory) diverges at a binding point").toBe(true);
    }, 3_600_000);
  }
});

export { run };
