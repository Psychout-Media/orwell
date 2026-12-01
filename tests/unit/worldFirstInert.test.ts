import { describe, it, expect } from "vitest";
import { createHash } from "node:crypto";
import { GameSessionRegistry } from "../../src/composition/registry";
import { composeRuntime } from "../../src/composition/runtime";
import { FakeClock } from "../../src/adapters/time/FakeClock";

/**
 * World first, slice S1 (ORW-1247): with the setting off (no message opts in) a fixed fixture turn produces an engine export and an assembled prompt byte-identical to main. The digests below were taken on the
 * slice's base (S0, the same engine as main for this path) by running this very fixture; the fixture exercises the call sites S1 routed through `engineMoveNpc` (ceremony gather, tour placement, approach) with no opt-in.
 */
async function run(): Promise<{ exportDigest: string; promptDigest: string }> {
  const seed = 41;
  const reg = composeRuntime({ clock: new FakeClock(), seed }).registry as GameSessionRegistry;
  const mcp = reg.resolver()("player", "inert");
  await mcp.callTool("createCharacter", { playerName: "The Player", seed, archetype: "floater" });
  const sess = reg.sandboxFor("inert").session as any;
  const prompts: string[] = [];
  for (let i = 1; i <= 8; i++) {
    await mcp.callTool("noteMessage", { messageId: `m${i}` });
    if (i === 4) { sess.live.pending = undefined; sess.live.competition = undefined; sess.live.ceremony = undefined; sess.live.champagneCircle = undefined; sess.ceremonyBeat = "nominations"; sess.ceremonyHeld = null; sess.gatherForCeremony(true); }
    prompts.push(sess.getMomentPrompt({ moment: "social" }).systemPrompt);
  }
  const h = (x: string) => createHash("sha256").update(x).digest("hex");
  return { exportDigest: h(JSON.stringify(sess.snapshot())), promptDigest: h(prompts.join("\n--\n")) };
}

describe("world first off: byte-identical to main", () => {
  it("a fixed fixture gives the pinned engine export and prompt digests", async () => {
    const a = await run();
    const b = await run();
    expect(b).toEqual(a); // deterministic fixture
    expect(a).toEqual({ exportDigest: "b202b620e52367d32e0bfcdc290cde4c668bc2a934a7494ceba6ff908cc5901e", promptDigest: "5dcb0a122fde59226329c55b38d1abae02296e2bfdba2eb18bcc3ad795848eb6" });
  });
});
