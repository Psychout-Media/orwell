import { describe, it, expect } from "vitest";
import { playUntil } from "./playedSeason";
import { PLAYER } from "../../src/domain/ids";

/**
 * ORW-1122 (constructed since ORW-1401): the scripted talking player plays a few messages; a houseguest B is brought into the player's room and no decision is pending, the player makes a safety deal with B, then
 * asks B for a package [vote, safety]. The package's second part would duplicate the live safety deal, so the WHOLE package is refused with a reason and no part is left
 * behind as a stand-alone deal (before: a bare null and an orphan vote deal). Only B's room is set by hand. Roles only.
 */
describe("a package with a part that duplicates a live deal is refused whole (played)", () => {
  it("refused with a reason; the deal count does not move; no orphan part", async () => {
    // ORW-1401 (built, not scanned): the same few played messages as the other ORW-1198 rebuilds, then a houseguest is brought into the player's room (the engine's own move) and the two asks are made through the real lever.
    // The old test played into week 3 for up to two seasons (about 120 s).
    let tried = 0;
    for (const seed of [1, 2, 3]) {
      const at = await playUntil(seed, (s) => s.msg >= 3 && (s.sess.livingIds() as string[]).length > 2 && !s.sess.getGameState().pending, { user: `wf-1122-${seed}`, maxMessages: 200 });
      const b = (at.sess.livingIds() as string[]).find((id) => id !== PLAYER)!;
      at.sess.presence.set(b, at.sess.presence.get(PLAYER));
      const deals = () => (at.sess.deals.all as Array<{ status: string; kind: string; parties: string[]; packageId?: string }>);
      const safety = await at.call("makeDeal", { with: b, kind: "safety", terms: "we keep each other safe this week" });
      if (!safety || (safety as { refused?: boolean }).refused) continue; // the houseguest said no to the first deal: nothing live to duplicate
      const before = deals().length;
      const pkg = await at.call("makeDeal", { with: b, kind: "package", terms: "a vote and safety", parts: [{ kind: "vote", terms: "I vote to keep you" }, { kind: "safety", terms: "and we keep each other safe" }] }) as { refused?: boolean; illegal?: string } | null;
      tried++;
      expect(pkg, `seed ${seed}: the package is refused with a reason, not a bare null`).toMatchObject({ refused: true });
      expect(typeof pkg!.illegal, "the refusal carries its reason").toBe("string");
      expect(deals().length - before, "no part was recorded").toBe(0);
      expect(deals().filter((d) => d.status === "open" && d.kind === "vote" && d.parties.includes(b) && d.parties.includes(PLAYER)).length, "no orphan vote deal").toBe(0);
    }
    expect(tried, "a season reached the double ask").toBeGreaterThan(0);
  }, 1_200_000);
});
