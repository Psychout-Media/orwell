import { describe, it, expect } from "vitest";
import { GameSessionRegistry } from "../../src/composition/registry";
import { composeRuntime } from "../../src/composition/runtime";
import { FakeClock } from "../../src/adapters/time/FakeClock";

/**
 * World first, slice S9 (ORW-1247): with the setting off (no message opts in) a turn is the same game even when the summon call is made on every message. No digest is pinned (other branches change the prompt text
 * and the export, and a pinned value fails the merge queue when two of them land together): the fixed fixture of main's worldFirstInert test is run twice in this test run, once with `summonHouseguest` called
 * for three houseguests on each message and once without any call, and the engine export and every assembled prompt must be identical.
 */
async function run(call: boolean): Promise<{ exportJson: string; prompts: string[]; answers: unknown[] }> {
  const seed = 41;
  const reg = composeRuntime({ clock: new FakeClock(), seed }).registry as GameSessionRegistry;
  const mcp = reg.resolver()("player", "inert");
  await mcp.callTool("createCharacter", { playerName: "The Player", seed, archetype: "floater" });
  const sess = reg.sandboxFor("inert").session as any;
  const prompts: string[] = [];
  const answers: unknown[] = [];
  for (let i = 1; i <= 8; i++) {
    await mcp.callTool("noteMessage", { messageId: `m${i}` });
    if (call) for (const n of sess.house.npcs.slice(0, 3)) answers.push(sess.summonHouseguest({ id: n.id, messageId: `m${i}` }));
    if (i === 4) { sess.live.pending = undefined; sess.live.competition = undefined; sess.live.ceremony = undefined; sess.live.champagneCircle = undefined; sess.ceremonyBeat = "nominations"; sess.ceremonyHeld = null; sess.gatherForCeremony(true); }
    prompts.push(sess.getMomentPrompt({ moment: "social" }).systemPrompt);
  }
  return { exportJson: JSON.stringify(sess.snapshot()), prompts, answers };
}

describe("world first off: the summon call is inert", () => {
  it("answers null every time and leaves the engine export and the prompts the same as a run that never calls it", async () => {
    const base = await run(false);
    const called = await run(true);
    expect(called.answers.length).toBe(24);
    expect(called.answers.every((x) => x === null)).toBe(true);
    expect(called.exportJson).toBe(base.exportJson);
    expect(called.prompts).toEqual(base.prompts);
  });
});
