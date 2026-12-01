import { describe, it, expect } from "vitest";
import { playUntil } from "./playedSeason";
import { PLAYER } from "../../src/domain/ids";

/**
 * ORW-1122 REAL PATH: the scripted talking player plays into week 3; with two houseguests in the room (A, B) and no decision pending, the player makes a safety deal with B, then
 * asks B for a package [vote, safety]. The package's second part would duplicate the live safety deal, so the WHOLE package is refused with a reason and no part is left
 * behind as a stand-alone deal (before: a bare null and an orphan vote deal). Nothing set by hand. Roles only.
 */
describe("a package with a part that duplicates a live deal is refused whole (played)", () => {
  it("refused with a reason; the deal count does not move; no orphan part", async () => {
    let tried = 0;
    for (const seed of [2, 3]) {
      const room = (s: any): string[] => (s.sess.livingIds() as string[]).filter((id) => id !== PLAYER && s.sess.presence.get(id) === s.sess.presence.get(PLAYER));
      let at;
      try { at = await playUntil(seed, (s) => (s.sess.live?.week ?? 0) >= 3 && !s.sess.getGameState().pending && room(s).length >= 1, { user: `wf-1122-${seed}`, maxMessages: 1500, survive: true }); } catch { continue; }
      const b = room(at)[0]!;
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
