import { describe, it, expect } from "vitest";
import { createHash } from "node:crypto";
import { GameSessionRegistry } from "../../src/composition/registry";
import { composeRuntime } from "../../src/composition/runtime";
import { FakeClock } from "../../src/adapters/time/FakeClock";

/**
 * World first, slice S9 (ORW-1247): with the setting off (no message opts in) a turn is byte-identical to main, even when the summon call is made on every message. This is the fixed fixture of the S1 inert test (same
 * seed, user and steps), with `summonHouseguest` called for a houseguest on each message; the engine export and the assembled prompt must give the digests pinned there, which were taken before any world-first change.
 */
async function run(): Promise<{ exportDigest: string; promptDigest: string; answers: unknown[] }> {
  const seed = 41;
  const reg = composeRuntime({ clock: new FakeClock(), seed }).registry as GameSessionRegistry;
  const mcp = reg.resolver()("player", "inert");
  await mcp.callTool("createCharacter", { playerName: "The Player", seed, archetype: "floater" });
  const sess = reg.sandboxFor("inert").session as any;
  const prompts: string[] = [];
  const answers: unknown[] = [];
  for (let i = 1; i <= 8; i++) {
    await mcp.callTool("noteMessage", { messageId: `m${i}` });
    for (const n of sess.house.npcs.slice(0, 3)) answers.push(sess.summonHouseguest({ id: n.id, messageId: `m${i}` }));
    if (i === 4) { sess.live.pending = undefined; sess.live.competition = undefined; sess.live.ceremony = undefined; sess.live.champagneCircle = undefined; sess.ceremonyBeat = "nominations"; sess.ceremonyHeld = null; sess.gatherForCeremony(true); }
    prompts.push(sess.getMomentPrompt({ moment: "social" }).systemPrompt);
  }
  const h = (x: string) => createHash("sha256").update(x).digest("hex");
  return { exportDigest: h(JSON.stringify(sess.snapshot())), promptDigest: h(prompts.join("\n--\n")), answers };
}

describe("world first off: the summon call is inert", () => {
  it("answers null every time and leaves the pinned engine export and prompt digests", async () => {
    const a = await run();
    expect(a.answers.every((x) => x === null)).toBe(true);
    expect({ exportDigest: a.exportDigest, promptDigest: a.promptDigest }).toEqual({ exportDigest: "93596324fc08eae387443127c344fea14d2ee4d50a1176bcd7b1ff8c5b912379", promptDigest: "314ecd4b09c567d2a19cae421c2b4a163b2031f34db2efc21afa404fc80b5a2a" });
  });
});
