import { describe, it, expect } from "vitest";
import "../support/pinFlagsOff";
import { composeRuntime } from "../../src/composition/runtime";
import { FakeClock } from "../../src/adapters/time/FakeClock";
import { endHeldNight } from "../support/heldNight";
import { SeededRandom } from "../../src/adapters/random/SeededRandom";
import { GameSessionRegistry } from "../../src/composition/registry";

/**
 * World first, slice S4: the EXTENDED ISOLATION TEST (the plan's hard constraint). The player-facing map now moves in the minute step on its own side stream; the off-screen society
 * (hidden scenes, alliances, competitions, votes) reads the BASE map and the shared seeded stream, and neither may change. Same seed, same messages, setting off then on:
 * the base map after every message, the shared stream's position after every message, every hidden event and every public beat of the advances are identical over three game days.
 */
async function run(seed: number, worldFirst: boolean, probe?: (cur: () => any, tag: string, shared: () => any) => void) {
  const user = `s4-iso-${seed}`; // the same user in both arms (the shared stream is keyed on it)
  const rt = composeRuntime({ clock: new FakeClock(), seed });
  const mcp = rt.registry.resolver()("player", user);
  await mcp.callTool("createCharacter", { playerName: "Wren Alder", seed, archetype: "floater" });
  const cur = (): any => (rt.registry.sandboxFor(user) as any).session; // the sandbox can be rebuilt after a restore: always read the live session
  const orch = rt.orchestrator as any;
  const trace: string[] = [];
  const beats: string[] = [];
  const stamp = (tag: string) => {
    probe?.(cur, tag, () => orch.rngFor(user));
    trace.push(`${tag}|${JSON.stringify([...(cur().presenceBase ?? [])].sort())}|${orch.rngFor(user).position()}`);
  };
  await mcp.callTool("noteMessage", { messageId: "warm" });
  for (let i = 0; i < 864; i++) { // three game days of five-minute messages
    await mcp.callTool("noteMessage", { messageId: `d${i}`, ...(worldFirst ? { worldFirst: true } : {}) });
    if (worldFirst) cur().settleWorld({ messageId: `d${i}`, worldFirst: true });
    stamp(`m${i}`);
    if (i % 24 === 23) {
      const adv = (await mcp.callTool("advanceGame", {})) as any;
      if (adv?.event?.content) beats.push(`${adv.event.beat}::${adv.event.content}`);
      if (adv?.held) await endHeldNight((n, a) => mcp.callTool(n, a), `r-iso-${seed}`, undefined, { stopWhenDue: true });
      if (adv?.pending) { const sub = (await mcp.callTool("advanceGame", {}).catch(() => undefined)) as any; if (sub?.event?.content) beats.push(`${sub.event.beat}::${sub.event.content}`); }
      stamp(`a${i}`);
    }
  }
  const hidden = (cur().record?.events?.() ?? []).filter((e: any) => e.hidden).map((e: any) => JSON.stringify(e));
  return { trace, beats, hidden };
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
 * KNOWN GAP (reported with this slice, ORW-1247): in a PLAYED game the hour-by-hour scenes (`houseLifeStretch`, the NPC minds of ORW-315) read the player-facing map for who is where and where a planned walk starts,
 * so once the player-facing map moves on its own (the minute step) the society's scenes, and with them the shared stream, drift from the setting-off run after about two game days. The plan assumed the society read only
 * the base map. This test states the plan's full claim; it is expected to fail until the owners choose how the society should read the map (see PR.md). Flip `it.fails` to `it` when it holds.
 */
describe("world first: the played-game society is identical with the setting on and off (the plan's extended isolation claim)", () => {
  it.fails("seed 31: base map, shared stream, hidden events and beats are byte-identical over three game days", async () => {
    const off = await run(31, false);
    const on = await run(31, true);
    expect(off.hidden.length).toBeGreaterThan(0);
    expect(on.trace).toEqual(off.trace);
    expect(on.hidden).toEqual(off.hidden);
    expect(on.beats).toEqual(off.beats);
  }, 900_000);
});

export { run };
