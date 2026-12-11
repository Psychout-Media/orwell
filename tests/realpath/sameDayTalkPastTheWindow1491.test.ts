import { describe, it, expect } from "vitest";
import { PLAYER } from "../../src/domain/ids";
import { playedGame } from "../support/playedGame";
import { firstSeedWhere } from "../support/firstSeedWhere";

/**
 * ORW-1491: the narrator is sent only the newest window of raw transcript rows, so something the player said earlier in the same in-game day can fall out of what is sent.
 * It must still be answerable from the engine: the scene the player recorded stays a witnessed past moment that recallSceneMemories returns for that houseguest, however many
 * messages later. Real path: a played game, the player's own recordInteraction through the player channel, 150 more player messages (well past the 60-row window), then the recall read the
 * front end weaves into the moment prompt. Roles only.
 */
describe("a scene the player recorded is still recalled long after it left the sent window (played)", () => {
  it("recallSceneMemories still returns it after 150 more messages", async () => {
    // the precondition is only that the game reaches a week-1 room with a houseguest to talk to; the seed is scanned, not pinned (ORW-880)
    const { at } = await firstSeedWhere(async (seed, sandbox) => {
      const g = playedGame({ seed, user: sandbox });
      g.playUntil(() => (g.s.getGameState() as { week?: number }).week! >= 1 && !g.s.getGameState().pending, 600, "week 1 open");
      const where = g.s.whereabouts()!;
      const presence = (g.s as unknown as { presence?: Map<string, string> }).presence;
      const living = g.s.livingIds().filter((id) => id !== PLAYER);
      const touched = living.find((id) => presence?.get(id) === where.room);
      return touched ? { g, touched } : undefined;
    }, { from: 1, to: 12, hint: 11, sandbox: (s) => `window-1491-${s}`, what: "a week-1 room with a houseguest in it" });
    const { g, touched } = at;
    const said = "the player swore to keep the cedar plan between the two of them";
    const res = await g.sb.mcp.player.callTool("recordInteraction", { initiator: PLAYER, witnessSet: [PLAYER, touched], content: said, kind: "chat" });
    expect((res as { eventId?: string }).eventId, "the scene was recorded").toBeTruthy();
    const read = async () => (await g.sb.mcp.player.callTool("recallSceneMemories", { withIds: [touched], cue: "the cedar plan" })) as { moments?: Array<Record<string, unknown>> };
    const text = (r: { moments?: Array<Record<string, unknown>> }) => JSON.stringify(r.moments ?? []);
    expect(text(await read()), "recalled right after it was said").toContain("cedar");
    for (let i = 0; i < 150; i++) g.s.noteMessage({ messageId: `later-${i}` });
    expect(text(await read()), "still recalled 150 messages later, past the 60-row window").toContain("cedar");
  }, 300_000);
});
