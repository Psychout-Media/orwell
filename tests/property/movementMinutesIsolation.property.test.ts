import { describe, it, expect } from "vitest";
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

/**
 * World first, slice S4: a played game with the setting on. The player-facing map moves in the minute step on its own side stream (keyed on the seed and the absolute game minute); the shared seeded stream and the
 * society's base map are not touched by the step. `run` plays opted-in five-minute messages with an advance every 24 (so some settles cover a long span); it records, after every message, the base map and the shared
 * stream's position, a digest of the PLAYER-FACING map and a digest of the room-event log. `restartAt` saves after those messages and continues in a fresh runtime and a fresh adapter built from the save.
 */
async function run(seed: number, worldFirst: boolean, opts: { messages?: number; restartAt?: number[] } = {}) {
  const user = `s4-iso-${seed}`; // the same user in every arm (the shared stream is keyed on it)
  const dir = mkdtempSync(join(tmpdir(), "orwell-s4-"));
  const build = () => { const rt = composeRuntime({ saveStore: new FileSaveStore(dir), clock: new FakeClock(), seed }); return { rt, mcp: rt.registry.resolver()("player", user) }; };
  let { rt, mcp } = build();
  await mcp.callTool("createCharacter", { playerName: "Wren Alder", seed, archetype: "floater" });
  const cur = (): any => (rt.registry.sandboxFor(user) as any).session; // the sandbox can be rebuilt after a restore: always read the live session
  const trace: string[] = [];
  const maps: string[] = [];
  const logs: string[] = [];
  const beats: string[] = [];
  const digest = (x: unknown) => createHash("sha256").update(JSON.stringify(x)).digest("hex").slice(0, 16);
  const stamp = (tag: string) => {
    trace.push(`${tag}|${JSON.stringify([...(cur().presenceBase ?? [])].sort())}|${(rt.orchestrator as any).rngFor(user).position()}`);
    maps.push(`${tag}|${digest([...(cur().presence ?? [])].sort())}`);
    logs.push(`${tag}|${digest(cur().roomEventLog().filter((e: any) => e.kind !== "production"))}`); // production gathers (a ceremony or competition calling the house) are timed by the orchestrator's tick order, which a reload does not carry; the map after each message is compared in full
  };
  const restart = async () => { // a deploy, or the routine unload of an idle sandbox: the save goes to a new runtime with a new adapter
    ({ rt, mcp } = build()); // the boot preload resumes the user from the durable save
  };
  await mcp.callTool("noteMessage", { messageId: "warm" });
  for (let i = 0; i < (opts.messages ?? 864); i++) { // three game days of five-minute messages
    await mcp.callTool("noteMessage", { messageId: `d${i}`, ...(worldFirst ? { worldFirst: true } : {}) });
    if (worldFirst) cur().settleWorld({ messageId: `d${i}`, worldFirst: true });
    stamp(`m${i}`);
    if (opts.restartAt?.includes(i)) await restart();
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
  return { trace, maps, logs, beats, hidden };
}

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
  for (const [seed, restarts] of [[31, [130, 143.5]], [22, [200]]] as Array<[number, number[]]>) {
    it(`seed ${seed}: same run twice; saved and reloaded at ${restarts.join(" and ")}: the same per-message map and room-event log`, async () => {
      const a = await run(seed, true, { messages: 432 });
      const b = await run(seed, true, { messages: 432 });
      expect(a.maps.some((m, i) => i > 0 && m.split("|")[1] !== a.maps[i - 1]!.split("|")[1])).toBe(true); // the map really moves
      expect(b.trace).toEqual(a.trace);
      expect(b.maps).toEqual(a.maps);
      expect(b.logs).toEqual(a.logs);
      expect(b.hidden).toEqual(a.hidden);
      expect(b.beats).toEqual(a.beats);
      for (const at of restarts) {
        const c = await run(seed, true, { messages: 432, restartAt: [at] });
        expect(c.maps, `restart at ${at}`).toEqual(a.maps);
        expect(c.logs, `restart at ${at}`).toEqual(a.logs);
        expect(c.trace, `restart at ${at}`).toEqual(a.trace);
        expect(c.beats).toEqual(a.beats);
      }
    }, 1_800_000);
  }
});

export { run };
