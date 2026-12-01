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
    const pulls: string[] = []; const maps: string[] = [];
    for (let i = 1; i <= 40; i++) {
      await mcp.callTool("noteMessage", { messageId: `m${i}` });
      if (i % 4 === 0) sess.presenceTick();
      if (i % 7 === 0) { sess.settleWorld({ messageId: `m${i}` }); expect(sess.presenceStepForMinutes?.(90, 100 + i) ?? []).toEqual([]); }
      pulls.push(JSON.stringify(ids.map((id) => sess.movementIntentFor(id)))); // the movement pulls themselves (the remembered favours and grudges scale them by MOVEMENT_MEMORY.gain): a changed gain changes these directly
      maps.push(JSON.stringify([...sess.presence].sort()) + JSON.stringify([...sess.presenceBase].sort()));
      if (i % 10 === 0) prompts.push(sess.getMomentPrompt({ moment: "social" }).systemPrompt);
    }
    const h = (x: string) => createHash("sha256").update(x).digest("hex");
    expect({ pulls: h(pulls.join("\n")), maps: h(maps.join("\n")), e: h(JSON.stringify(sess.snapshot())), p: h(prompts.join("\n--\n")) }).toEqual({ pulls: "db3f56cedb22bc751be4918e1df10d5b085862bc29e351778dac2c91e2a2da77", maps: "d611f16e2a0f6dc6add8486e64d0bb17705775586a59bc5bafe2fcfd48dfe00f", e: "86892caa6561f48443e3cb82026daaf7e50e2801e099db018d6f07ffcb96e9a5", p: "c63a125943c1907117d6699033c23389d4035254a43e125db1411feafc1e16cd" });
  }, 120_000);
});
