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
  // the engine's own record of every move with its category: production (the staged premiere) and summons are outside the owners' bound, so they are not counted
  const moves: Array<{ id: string; from: string; to: string; category: string }> = [];
  const orig = sess.engineMoveNpc.bind(sess);
  sess.engineMoveNpc = (id: string, to: string, opts: { category: string }) => {
    const from = sess.presence.get(id) as string;
    const ok = orig(id, to, opts) as boolean;
    if (ok && from !== to) moves.push({ id, from, to, category: opts?.category });
    return ok;
  };
  return { mcp, sess, moves };
}
const OUTSIDE_THE_BOUND = new Set(["show-pacing", "summoned"]);
/** entrances and exits of the player's room this message, from the ACTUAL room changes (whatever path moved them), leaving out houseguests the engine moved by a production or summons mover */
function roomMoves(moves: Array<{ id: string; category: string }>, mark: number, before: Map<string, string>, me: string, sess: any): number {
  const room = before.get(me);
  const outside = new Set(moves.slice(mark).filter((m) => OUTSIDE_THE_BOUND.has(m.category)).map((m) => m.id));
  let n = 0;
  for (const [who, r] of sess.presence as Map<string, string>) {
    if (who === me || outside.has(who)) continue;
    const was = before.get(who);
    if (was !== undefined && ((was === room) !== (r === sess.presence.get(me)))) n++;
  }
  return n;
}
const SEEDS = [1, 2, 3, 4, 5, 6, 7, 8];
/** per message, the entrances and exits of the player's room by movers the bound covers, over `n` plain world-first messages */
async function perMessage(seed: number, n: number, user: string, minuteMap = true): Promise<number[]> {
  const { mcp, sess, moves } = await start(seed, user);
  sess.setMinuteMapEnabled(minuteMap);
  const me = sess.house.player.id as string;
  const out: number[] = [];
  for (let i = 0; i < n; i++) {
    const mark = moves.length;
    const before = new Map<string, string>(sess.presence);
    await mcp.callTool("noteMessage", { messageId: `plain-${i}`, worldFirst: true });
    await mcp.callTool("settleWorld", { messageId: `plain-${i}`, worldFirst: true });
    out.push(roomMoves(moves, mark, before, me, sess));
  }
  return out;
}
const sum = (xs: number[]): number => xs.reduce((a, b) => a + b, 0);
const worstWindow = (xs: number[]): number => { let w = 0; for (let a = 0; a + 10 <= xs.length; a++) w = Math.max(w, sum(xs.slice(a, a + 10))); return w; };

describe("ORW-1243 slice 3: the house follows the game clock, not the message count", () => {
  it("in every window of ten plain messages the covered movers bring at most the owners' bound of entrances and exits, on every seed", async () => {
    for (const seed of SEEDS) expect(worstWindow(await perMessage(seed, 60, `gm-${seed}`)), `seed ${seed}`).toBeLessThanOrEqual(WORLD_FIRST_ROOM_RATE.max.moves);
  }, 900_000);
  it("control: the house is not frozen: over a long run (hours of game time) people do come and go, on some seed", async () => {
    let total = 0;
    for (const seed of SEEDS) total += sum(await perMessage(seed, 80, `gm-long-${seed}`));
    expect(total).toBeGreaterThan(0);
  }, 900_000);
});
