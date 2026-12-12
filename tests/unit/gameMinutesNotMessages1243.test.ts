import { describe, it, expect } from "vitest";
import { GameSessionRegistry } from "../../src/composition/registry";
import { composeRuntime } from "../../src/composition/runtime";
import { FakeClock } from "../../src/adapters/time/FakeClock";
import { WORLD_FIRST_ROOM_RATE } from "../../src/engine/presenceConstants";

/**
 * ORW-1243 slice 3 (TC-2.3, acceptance 2): the house moves on game minutes, not on how many messages the player types. Real path through the player channel, world-first turns (the shipped contract), a stable
 * scene: ten plain messages in one room bring at most the owners' bound of entrances and exits in the player's room. Roles only; a replay seed set.
 */
async function start(seed: number, user: string) {
  const rt = composeRuntime({ clock: new FakeClock(), seed });
  const reg = rt.registry as GameSessionRegistry;
  const mcp = reg.resolver()("player", user);
  await mcp.callTool("createCharacter", { playerName: "The Player", seed, archetype: "floater" });
  const sess = (reg.sandboxFor(user) as any).session as any;
  await mcp.callTool("noteMessage", { messageId: "warm" });
  return { mcp, sess };
}
const SEEDS = [1, 2, 3, 4, 5, 6, 7, 8];
/** entrances and exits of the player's room over `n` plain world-first messages */
async function roomChanges(seed: number, n: number, user: string, minuteMap = true): Promise<number> {
  const { mcp, sess } = await start(seed, user);
  sess.setMinuteMapEnabled(minuteMap);
  const me = sess.house.player.id as string;
  let changes = 0;
  for (let i = 0; i < n; i++) {
    const room = sess.presence.get(me);
    const before = new Map<string, string>(sess.presence);
    const id = `plain-${i}`;
    await mcp.callTool("noteMessage", { messageId: id, worldFirst: true });
    await mcp.callTool("settleWorld", { messageId: id, worldFirst: true });
    for (const [who, r] of sess.presence as Map<string, string>) {
      if (who === me) continue;
      const was = before.get(who);
      if (was !== undefined && ((was === room) !== (r === sess.presence.get(me)))) changes++;
    }
  }
  return changes;
}

describe("ORW-1243 slice 3: the house follows the game clock, not the message count", () => {
  it("ten plain messages in one room bring at most the owners' bound of entrances and exits, on every seed", async () => {
    for (const seed of SEEDS) {
      const c = await roomChanges(seed, 10, `gm-${seed}`);
      expect(c, `seed ${seed}`).toBeLessThanOrEqual(WORLD_FIRST_ROOM_RATE.max.moves);
    }
  }, 600_000);
  it("control: the house is not frozen: over a long run of messages (hours of game time) people do come and go, on some seed", async () => {
    let total = 0;
    for (const seed of SEEDS) total += await roomChanges(seed, 80, `gm-long-${seed}`);
    expect(total).toBeGreaterThan(0);
  }, 900_000);
  it("the bound holds in every window of ten messages across a long run, not only the first ten, on every seed", async () => {
    for (const seed of SEEDS.slice(0, 4)) {
      const { mcp, sess } = await start(seed, `gm-win-${seed}`);
      const me = sess.house.player.id as string;
      const perMessage: number[] = [];
      for (let i = 0; i < 60; i++) {
        const before = new Map<string, string>(sess.presence);
        const room = before.get(me);
        const id = `w-${i}`;
        await mcp.callTool("noteMessage", { messageId: id, worldFirst: true });
        await mcp.callTool("settleWorld", { messageId: id, worldFirst: true });
        let c = 0;
        for (const [who, r] of sess.presence as Map<string, string>) { if (who === me) continue; const was = before.get(who); if (was !== undefined && ((was === room) !== (r === sess.presence.get(me)))) c++; }
        perMessage.push(c);
      }
      for (let a = 0; a + 10 <= perMessage.length; a++) {
        expect(perMessage.slice(a, a + 10).reduce((x, y) => x + y, 0), `seed ${seed}, messages ${a}..${a + 9}`).toBeLessThanOrEqual(WORLD_FIRST_ROOM_RATE.max.moves);
      }
    }
  }, 900_000);
  it("control: with the minute map switched off the per-message tick breaks the bound on some seed, so the test can fail", async () => {
    let over = 0;
    for (const seed of SEEDS) if ((await roomChanges(seed, 10, `gm-off-${seed}`, false)) > WORLD_FIRST_ROOM_RATE.max.moves) over++;
    expect(over).toBeGreaterThan(0);
  }, 600_000);
});
