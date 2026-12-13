import { describe, it, expect } from "vitest";
import { playSeason, LEVER_PROBES } from "../support/whatFired/player";
import { firstSeedWhere } from "../support/firstSeedWhere";

/**
 * ORW-1563: the nightly report's scripted player keeps its late-game moves for week 9 on, and a season that voted it out first measured every flag behind them as ZERO. With `probeLevers` each of those moves is
 * tried early, through the player channel, so the flags behind them are measured whatever week the player leaves.
 * The seed is picked, not pinned: the claim needs a season the player is still in when the early weeks are over (a house that votes the player out first cannot show the probes).
 */
describe("ORW-1563 REAL PATH: the what-fired player reaches the late-game levers early", () => {
  it("pitches deals, accuses a tie and makes public claims before the week its late moves begin", async () => {
    const want = (n: string): number => LEVER_PROBES.filter((m) => m === n).length;
    const { at: r } = await firstSeedWhere(async (seed, sandbox) => {
      const season = await playSeason({ seed, user: sandbox, maxMessages: 2000, survive: true, probeLevers: true, narratorView: false, watch: async ({ sess }) => (sess.live?.week ?? 0) >= 4 });
      return season.crashes.length || season.playerOutWeek == null ? season : undefined; // a crash is never skipped past
    }, { from: 1, to: 12, hint: 2 /* ORW-853: was 1 (already stale on main, where 4 qualified); the season-keyed player-action stream re-rolls the probed scenes, and seed 2 is now the first survivor at week 4 */, sandbox: (seed) => `orw1563-probes-${seed}`, what: "a season the surviving player is still in at week 4" });
    expect(r.crashes).toEqual([]);
    for (const move of ["makeDeal", "accuseTie", "exposeSecret"]) expect(r.tried[move] ?? 0, move).toBeGreaterThanOrEqual(want(move));
  }, 900_000);
});
