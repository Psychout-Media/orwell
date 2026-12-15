import { describe, it, expect } from "vitest";
import { PLAYER } from "../../src/domain/ids";
import { firstStop, wfScan, type Stop } from "./playedSeason";

/**
 * ORW-1634 (A54, ORWELL_NPC_MEMORY_SPEECH), in a PLAYED season. The scripted player talks and makes deals; the houseguests' memory ledger fills from those real scenes (nothing is written by hand).
 * The moment a houseguest in the player's room holds a memory of the player, the narrator's voice view for them (`npcVoice`, the player channel) carries `rememberedAboutYou`, in plain words
 * with no kind slug and no digit. With the switch off (`ORWELL_NPC_MEMORY_SPEECH=0`) the key is absent. Roles only.
 */
const holder = async (s: Stop): Promise<string | undefined> => {
  const w = await s.call("whereabouts", {});
  const ledger = (s.sess.live.npcMemory ?? {}) as Record<string, Record<string, unknown[]>>;
  return ((w?.present ?? []) as Array<{ id: string }>).map((p) => p.id).find((id) => id !== PLAYER && (ledger[id]?.[PLAYER]?.length ?? 0) > 0);
};
describe("a houseguest's memory of the player reaches the narrator's voice view (played)", () => {
  it("a present houseguest who holds a memory of the player is handed it in plain words", async () => {
    const at = await firstStop(async (s) => (await holder(s)) !== undefined, wfScan(1, "a houseguest in the player's room holds a memory of the player"), { maxMessages: 120 });
    const id = (await holder(at))!;
    const v = await at.call("npcVoice", { id });
    expect(Array.isArray(v?.rememberedAboutYou), "the voice view carries the memory").toBe(true);
    expect(v.rememberedAboutYou.length).toBeGreaterThan(0);
    expect(v.rememberedAboutYou.length).toBeLessThanOrEqual(3);
    const blob = JSON.stringify(v.rememberedAboutYou);
    expect(blob).not.toMatch(/\d/);
    expect(blob).not.toMatch(/scene-|deal-|severity/);
  }, 300_000);
});
