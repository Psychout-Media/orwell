import { describe, it, expect } from "vitest";
import { GameSessionRegistry } from "../../src/composition/registry";
import { composeRuntime } from "../../src/composition/runtime";
import { FakeClock } from "../../src/adapters/time/FakeClock";

/**
 * ORW-1566: ORW-1520 (the player follows a houseguest with no room named; several houseguests called on one message each get the engine's own answer), reached through the
 * player channel of a seeded game: the placements are the real ones of a played game, never set by the test. Roles only.
 */
const start = async (seed: number, user: string) => {
  const reg = composeRuntime({ clock: new FakeClock(), seed }).registry as GameSessionRegistry;
  const mcp = reg.resolver()("player", user);
  await mcp.callTool("createCharacter", { playerName: "The Player", seed, archetype: "floater" });
  await mcp.callTool("noteMessage", { messageId: "warm" });
  return { mcp, sess: reg.sandboxFor(user).session as any };
};

describe("ORW-1566 played: following and calling", () => {
  it("ORW-1520: following someone elsewhere walks the player to where they are; the engine answers every houseguest called at once on its own", async () => {
    let followed = 0, called = 0, apart = 0;
    for (const seed of [11, 23, 37]) {
      const { mcp, sess } = await start(seed, `orw1566-f${seed}`);
      const me = sess.house.player.id as string;
      for (let t = 0; t < 14; t++) {
        const mid = `t${t}`;
        await mcp.callTool("noteMessage", { messageId: mid, worldFirst: true });
        const mine = sess.presence.get(me);
        const others = sess.house.npcs.map((n: any) => n.id as string).filter((id: string) => sess.presence.get(id) !== undefined && sess.presence.get(id) !== mine);
        if (others.length >= 2) {
          const [x, y] = others as [string, string];
          const a = (await mcp.callTool("summonHouseguest", { id: x, messageId: mid })) as any;
          const b = (await mcp.callTool("summonHouseguest", { id: y, messageId: mid })) as any;
          if (a && b) {
            called++;
            if (a.outcome !== b.outcome) apart++;
            expect(["comes", "on-the-way", "not-coming"]).toContain(b.outcome);
            expect(await mcp.callTool("summonHouseguest", { id: x, messageId: mid }), "the first answer stands after the second was called").toEqual(a);
            expect(await mcp.callTool("summonHouseguest", { id: y, messageId: mid }), "a retry repeats the answer").toEqual(b);
          }
        }
        const target = others.find((id: string) => sess.presence.get(id) !== sess.presence.get(me));
        if (target && sess.presence.get(target) !== sess.presence.get(me)) {
          const r = (await mcp.callTool("searchForHouseguest", { name: target, follow: true })) as any;
          if (r.search.outcome === "found" && r.search.legs?.length) {
            followed++;
            expect(sess.presence.get(me), "the player went to where the houseguest is").toBe(sess.presence.get(target));
          }
        }
        await mcp.callTool("settleWorld", { messageId: mid, worldFirst: true });
      }
    }
    expect(followed, "a followed houseguest was reached in play").toBeGreaterThanOrEqual(1);
    expect(apart, "two houseguests called on one message were given different answers, each their own").toBeGreaterThanOrEqual(1);
    expect(called, "houseguests were called in pairs in play").toBeGreaterThanOrEqual(1);
  }, 120_000);
});
