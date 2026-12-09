import { describe, it, expect } from "vitest";
import { playUntil } from "../realpath/playedSeason";

/**
 * ORW-1582 (dev practice week 2026-12-08): a quiz was narrated as standing on posts, and the player, put out in the first round, was narrated competing to the end. The narrator was told only that a
 * competition was in session. Real path: a played season up to a live competition, then the narrator's own per-turn prompt.
 */
describe("the narrator is told which competition is running (played)", () => {
  it("its name, its kind and its premise are in the prompt while it is in session", async () => {
    const at = await playUntil(4, (s) => s.sess.whereabouts()?.houseEvent?.comp !== undefined, { user: "orw1582", maxMessages: 1500 });
    const comp = at.sess.whereabouts()!.houseEvent!.comp!;
    const prompt = at.sess.getMomentPrompt({}).systemPrompt as string;
    expect(prompt).toContain(`THE CONTEST ITSELF: "${comp.name}", a ${comp.format} competition.`);
    expect(prompt).toContain(comp.premise);
  }, 600_000);
});
