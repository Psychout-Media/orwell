import { describe, it, expect } from "vitest";
import { GameSessionRegistry } from "../../src/composition/registry";
import { composeRuntime } from "../../src/composition/runtime";
import { FakeClock } from "../../src/adapters/time/FakeClock";
import { WORLD_BLOCK_HEADING } from "../../src/engine/worldBlock";

/**
 * World first, slice S7 (ORW-1285 / TC-2.8 crit 1): with this turn's world block going to the narrator, the prompt holds exactly ONE list of who is here. The game context, the hard constraints and the
 * Show Brief point at the block instead of repeating it, so no two lists can disagree. Without the block (the setting off, or no snapshot) every one of them still lists who is here, as before.
 */

/** A line that lists who is with the player, in any of the blocks the narrator is handed. */
const WHO_IS_HERE = /^\s*(?:With you|Here with you|HERE with you|Already inside the house[^:\n]*):|The ONLY people with the player right now(?: \(at the player's end\))? are: /gm;
const count = (t: string | undefined): number => (t ? (t.match(WHO_IS_HERE) ?? []).length : 0);

async function turn(user: string, seed: number) {
  const reg = composeRuntime({ clock: new FakeClock(), seed }).registry as GameSessionRegistry;
  const mcp = reg.resolver()("player", user);
  await mcp.callTool("createCharacter", { playerName: "The Player", seed, archetype: "floater" });
  const sess = reg.sandboxFor(user).session as any;
  await mcp.callTool("noteMessage", { messageId: "warm" });
  await mcp.callTool("noteMessage", { messageId: "m1", worldFirst: true });
  return { sess, v: sess.settleWorld({ messageId: "m1", worldFirst: true }) as { snapshotId: string } };
}

const lists = (mp: any): number => count(mp.systemPrompt) + count(mp.hardConstraints) + count(mp.showBrief?.text) + count(mp.worldBlock);

describe("TC-2.8 crit 1: one list of who is here", () => {
  for (const seed of [23, 41, 77]) {
    it(`seed ${seed}: with the block, the game context, hard constraints and Show Brief point at it; without it they each list who is here`, async () => {
      const { sess, v } = await turn(`s7-${seed}`, seed);
      const off = sess.getMomentPrompt({ moment: "social", worldFirst: true, brief: {} });
      const on = sess.getMomentPrompt({ moment: "social", worldFirst: true, snapshotId: v.snapshotId, brief: {} });
      expect(on.worldBlock).toContain(WORLD_BLOCK_HEADING);
      expect(lists(off), "before S7, or with no snapshot: the lists repeat").toBeGreaterThanOrEqual(2);
      expect(count(on.worldBlock), "the block lists who is here").toBe(1);
      expect(lists(on), "with the block: exactly one list").toBe(1);
      // each old block points at the block instead
      expect(on.systemPrompt).toContain("the THIS TURN block at the end of the prompt");
      if (on.hardConstraints) expect(on.hardConstraints).toContain("the ones the THIS TURN block (the last message) lists with the player");
      if (on.showBrief) {
        expect(on.showBrief.text).toContain("the THIS TURN block (the last message)");
        expect(on.showBrief.text).not.toMatch(/^In view:/m);
        expect(on.showBrief.text).not.toMatch(/^Turned in for the night:/m);
      }
      expect(on.systemPrompt).not.toContain("In view (each room you can SEE INTO");
      expect(on.systemPrompt).not.toContain("SINCE YOU SPOKE (engine truth");
    });
  }

  it("the HUD view never carries the narration-only mark", async () => {
    const { sess, v } = await turn("s7-hud", 23);
    sess.getMomentPrompt({ moment: "social", worldFirst: true, snapshotId: v.snapshotId, brief: {} });
    expect((sess.getGameState() as { worldBlockOn?: unknown }).worldBlockOn).toBeUndefined();
  });
});
