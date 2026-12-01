import { describe, it, expect } from "vitest";
import { createHash } from "node:crypto";
import { GameSessionRegistry } from "../../src/composition/registry";
import { composeRuntime } from "../../src/composition/runtime";
import { FakeClock } from "../../src/adapters/time/FakeClock";

/** World first, slice S4: with the setting off the player-facing map moves exactly as on main (own file: the pinned digests must not depend on what an earlier test left in the process). */
async function start(seed: number, user: string) {
  const reg = composeRuntime({ clock: new FakeClock(), seed }).registry as GameSessionRegistry;
  const mcp = reg.resolver()("player", user);
  await mcp.callTool("createCharacter", { playerName: "Wren Alder", seed, archetype: "floater" });
  const sb = reg.sandboxFor(user) as any;
  await mcp.callTool("noteMessage", { messageId: "warm" });
  await mcp.callTool("advanceGame", {});
  return { mcp, sess: sb.session as any };
}

describe("world first off: the player-facing map moves exactly as on main", () => {
  it("keeps the fixed export and prompt digests (ticks, settle without opt-in, the minute step refused)", async () => {
    const { mcp, sess } = await start(51, "s4-off");
    const prompts: string[] = [];
    for (let i = 1; i <= 40; i++) {
      await mcp.callTool("noteMessage", { messageId: `m${i}` });
      if (i % 4 === 0) sess.presenceTick();
      if (i % 7 === 0) { sess.settleWorld({ messageId: `m${i}` }); expect(sess.presenceStepForMinutes?.(90, 100 + i) ?? []).toEqual([]); }
      if (i % 10 === 0) prompts.push(sess.getMomentPrompt({ moment: "social" }).systemPrompt);
    }
    const h = (x: string) => createHash("sha256").update(x).digest("hex");
    expect({ e: h(JSON.stringify(sess.snapshot())), p: h(prompts.join("\n--\n")) }).toEqual({ e: "24deca684cb60f4bad4339db48a037c4a07c4ac3779e86d3cc7a642905fae11d", p: "04ddc779057614b45f32ddf62f81efc91e6364bd11c038ca2eabccc70a6ee0db" });
  }, 120_000);
});
