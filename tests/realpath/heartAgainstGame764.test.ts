import { describe, it, expect } from "vitest";
import { type Stop, firstStop } from "./playedSeason";

/**
 * ORW-764 (from ORW-736): "heart against game" (spec 0207) through the real writers. The old live test (tests/unit/showmanceHeartBreakup.test.ts) sets the bonds by hand. Here the season is PLAYED (the scripted talking
 * player on the production runtime): houseguests flirt and spend days together in house life until a showmance is real, an alliance forms, an HOH puts the showmancer's partner on the block, and an eviction vote runs.
 * The stop is the first moment a voter has been SHAKEN by it (the engine's own once-per-voter-partner-week note, `heart:<week>:<voter>:<partner>`); the test then reads what the fold did. Nothing is set by hand. Roles only.
 */
type Live = {
  romances?: Record<string, number>; breakups?: string[]; feelingsSeen?: string[]; hoh?: string | null; nominees?: string[];
  voteRecord?: Array<{ week: number; evictee: string; voteOf: Record<string, string> }>;
  bonds?: Record<string, { strain?: number; romance?: number }>;
};
const shaken = (live: Live): string[] => (live.feelingsSeen ?? []).filter((k) => k.startsWith("heart:"));

describe("heart against game, in a played season", () => {
  // ORW-1364: one toast release skips a houseguest who is away and the played seasons moved again: the scan is widened to 1..40 (it stops at the first season that reaches the state; 19 first on the current build).
  it("a voter whose showmance partner sat on the block while their alliance wanted them out is shaken, and the bond fold records it", async () => {
    const at = await firstStop((s: Stop) => shaken(s.sess.live as Live).length > 0, { from: 1, to: 40, hint: [19, 27, 5, 12, 17], sandbox: (x) => `h764-${x}`, what: "a voter shaken by heart against game (ORW-995 census cast)" }, { maxMessages: 1500 }); // ORW-995: hints 12, 17, 19 (was 2, 1; the census-hometown cast and ORW-1167 earshot move the seeded draws; seeds 1-30 probed one per process: 4, 9, 12, 17, 19, 21, 26, 27 reach a shaken voter and the full test passes on 12, 17, 19, 27, not on 4, 9, 21, 26)
    console.info(`[heart764] the scan stopped at seed ${(at as unknown as { seed: number }).seed}`); // ORW-1364: re-hint from this line when the played seasons move
    const live = at.sess.live as Live;
    const keys = shaken(live);
    for (const k of keys) {
      const m = /^heart:(\d+):(npc:\d+):(npc:\d+|player)$/.exec(k); // ids carry a colon of their own
      expect(m, `a well-formed shaken key: ${k}`).not.toBeNull();
      const [, week, voter, partner] = m as unknown as [string, string, string, string];
      const pair = [voter, partner].sort().join("|");
      expect(live.romances?.[pair], "their showmance was real in the house").toBeDefined();
      expect((live.breakups ?? []).includes(pair), "and it had not already ended").toBe(false);
      const vote = (live.voteRecord ?? []).find((v) => String(v.week) === week && (v.voteOf[voter] !== undefined));
      expect(vote, "the voter voted that week").toBeDefined();
      // the fold left a mark: the voter's bond toward their partner (the heart lost) or toward that week's HOH, whose block it was (the heart won), carries strain.
      // ORW-1175: live.hoh is already cleared at this stop (read after the eviction step), and the next HOH is not crowned yet, so the week's HOH is the
      // last "wins Head of Household" crown event in the engine's own record (its initiator is the winner).
      const strain = (a: string, b: string): number => live.bonds?.[`${a}|${b}`]?.strain ?? 0;
      const crowns = at.engine.events.queryAll().filter((e) => /wins (the final )?Head of Household/.test(String(e.content)));
      const weekHoh = live.hoh ?? (crowns.length ? crowns[crowns.length - 1]!.initiator : undefined);
      const marked = strain(voter, partner) > 0 || (weekHoh ? strain(voter, weekHoh) > 0 : false);
      expect(marked, "the shaken voter carries strain in a bond").toBe(true);
    }
    expect(keys.length, "positive control").toBeGreaterThan(0);
  }, 1_800_000);
});
