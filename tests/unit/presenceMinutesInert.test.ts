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
    // The fixture must REACH the movement tunables: remembered favours and grudges bend where houseguests go (MOVEMENT_MEMORY), so a changed gain or threshold changes the map, the digests and this test.
    sess.setNpcMemoryEnabled(true); sess.setNpcMemoryStandaloneEnabled(true);
    const ids: string[] = sess.livingIds().filter((i: string) => i !== sess.house.player.id);
    sess.live.npcMemory = {};
    ids.slice(0, 6).forEach((holder, k) => { sess.live.npcMemory[holder] = { [ids[(k + 1) % ids.length]!]: [{ kind: "veto-saved", week: sess.live.week, severity: 1 }], [ids[(k + 2) % ids.length]!]: [{ kind: "deal-broken", week: sess.live.week, severity: 1 }] }; });
    expect(Math.abs(sess.memoryTiltFor(ids[1], ids[0]))).toBeGreaterThan(0.02); // a tilt is really exercised
    const prompts: string[] = [];
    for (let i = 1; i <= 40; i++) {
      await mcp.callTool("noteMessage", { messageId: `m${i}` });
      if (i % 4 === 0) sess.presenceTick();
      if (i % 7 === 0) { sess.settleWorld({ messageId: `m${i}` }); expect(sess.presenceStepForMinutes?.(90, 100 + i) ?? []).toEqual([]); }
      if (i % 10 === 0) prompts.push(sess.getMomentPrompt({ moment: "social" }).systemPrompt);
    }
    const h = (x: string) => createHash("sha256").update(x).digest("hex");
    expect({ e: h(JSON.stringify(sess.snapshot())), p: h(prompts.join("\n--\n")) }).toEqual({ e: "ea2aa58b28848da058e9ec04af21c59dd3c4fc9ac8ceaa4e30654e71b486648b", p: "fe2bf48794fa3ad7ce85aaca8d286081e6fd677968c31201eb2b01eed4060c2e" });
  }, 120_000);
});
