import { describe, it, expect } from "vitest";
import { composeRuntime } from "../../src/composition/runtime";
import { FakeClock } from "../../src/adapters/time/FakeClock";
import { SeededRandom } from "../../src/adapters/random/SeededRandom";
import { GameSessionRegistry } from "../../src/composition/registry";

/** World first, slice S4: what the society reads is untouched by the minute step (the played-game claim is in tests/property/movementMinutesIsolation.property.test.ts). */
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

describe("world first: the minute step and the tick leave the society's inputs alone (ORW-1247 S4)", () => {
  for (const seed of [12, 13, 14]) {
    it(`seed ${seed}: from the same state, one society tick draws the same numbers from the shared stream and leaves the same base map, setting on or off`, async () => {
      const off = await twin(seed, false);
      const on = await twin(seed, true);
      expect(JSON.stringify([...on.presenceBase].sort())).toBe(JSON.stringify([...off.presenceBase].sort()));
      for (let k = 0; k < 1; k++) { // one tick from identical state (later ticks differ through the played-game layers that read what houseguests saw: see the property file)
        const a = new SeededRandom(1000 + k), b = new SeededRandom(1000 + k);
        off.presenceTick(a);
        on.presenceTick(b);
        expect(b.position(), `tick ${k}: shared-stream draws`).toBe(a.position());
        expect(JSON.stringify([...on.presenceBase].sort()), `tick ${k}: base map`).toBe(JSON.stringify([...off.presenceBase].sort()));
        expect(on.presenceTickCount).toBe(off.presenceTickCount);
      }
    }, 120_000);
    it(`seed ${seed}: the minute step never touches the base map, the tick count or the shared stream's inputs`, async () => {
      const on = await twin(seed, true);
      on.live.premiereEntrance = undefined; on.live.champagneCircle = undefined; // main now holds the opening circle until calm releases it; the step waits for the house, so start from a calm house
      const base = JSON.stringify([...on.presenceBase].sort()), count = on.presenceTickCount;
      let moved = 0;
      for (let k = 0; k < 300; k++) { on.worldFirstMsgNo++; moved += on.presenceStepForMinutes(90, 7000 + k * 90).length; } // each step is one more message (the owners' bound counts messages)
      expect(moved).toBeGreaterThan(5);
      expect(JSON.stringify([...on.presenceBase].sort())).toBe(base);
      expect(on.presenceTickCount).toBe(count);
    }, 120_000);
  }
});

