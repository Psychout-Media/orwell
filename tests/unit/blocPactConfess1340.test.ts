import { describe, it, expect } from "vitest";
import { GameSessionRegistry } from "../../src/composition/registry";
import { composeRuntime } from "../../src/composition/runtime";
import { FakeClock } from "../../src/adapters/time/FakeClock";
import { PLAYER } from "../../src/domain/ids";

/** 0212 slice 4 / ORW-1340: the confession route. A breaker may own up to the kept member they are closest to; the rest of the pool stays sealed. Roles only. */
async function setup(seed: number, user: string) {
  const reg = composeRuntime({ clock: new FakeClock(), seed }).registry as GameSessionRegistry;
  const mcp = reg.resolver()("player", user);
  await mcp.callTool("createCharacter", { playerName: "The Player", seed, archetype: "floater" });
  const sess = reg.sandboxFor(user).session as any;
  const [b, k1, k2] = sess.livingIds().filter((i: string) => i !== PLAYER) as string[];
  return { sess, b, k1, k2 };
}

describe("0212 slice 4: a breaker may own up", () => {
  it("owns up only when they broke, only to a kept member (the closest), never the player", async () => {
    let owned = 0;
    for (const seed of [3, 5, 7, 11, 13, 17, 19, 23]) {
      const w = await setup(seed, `u1340c-${seed}`);
      w.sess.rel.bondStrength = (a: string, c: string) => (a === w.b && c === w.k1 ? 0.9 : 0.4);
      const r = w.sess.pactConfessions("pact:1", [PLAYER, w.b, w.k1, w.k2].sort(), { [w.b]: "broken", [w.k1]: "kept", [w.k2]: "kept" });
      expect(r.length).toBeLessThanOrEqual(1);
      for (const c of r) { owned++; expect(c).toEqual({ breaker: w.b, wronged: w.k1 }); }
      expect(w.sess.pactConfessions("pact:1", [w.b, w.k1, w.k2], { [w.b]: "kept", [w.k1]: "kept", [w.k2]: "kept" })).toEqual([]);
      expect(w.sess.pactConfessions("pact:1", [w.b, w.k1], { [w.b]: "broken", [w.k1]: "broken" })).toEqual([]);
      expect(w.sess.pactConfessions("pact:1", [PLAYER, w.b], { [PLAYER]: "broken", [w.b]: "kept" })).toEqual([]);
    }
    expect(owned).toBeGreaterThan(0); // an honest breaker owns up on some seeds
  });

  it("the same seed gives the same confession (keyed, no shared rng)", async () => {
    const a = await setup(7, "u1340c-a"), b = await setup(7, "u1340c-b");
    const run = (w: any) => w.sess.pactConfessions("pact:1", [w.b, w.k1, w.k2].sort(), { [w.b]: "broken", [w.k1]: "kept", [w.k2]: "kept" });
    expect(run(a)).toEqual(run(b));
  });
});
