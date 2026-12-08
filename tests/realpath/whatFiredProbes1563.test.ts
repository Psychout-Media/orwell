import { describe, it, expect } from "vitest";
import { playSeason, LEVER_PROBES } from "../support/whatFired/player";

/**
 * ORW-1563: the nightly report's scripted player keeps its late-game moves for week 9 on, and a season that voted it out first measured every flag behind them as ZERO. With `probeLevers` each of those moves is
 * tried early, through the player channel, so the flags behind them are measured whatever week the player leaves.
 */
describe("ORW-1563 REAL PATH: the what-fired player reaches the late-game levers early", () => {
  it("pitches deals, accuses a tie and makes public claims before the week its late moves begin", async () => {
    const want = (n: string): number => LEVER_PROBES.filter((m) => m === n).length;
    const r = await playSeason({ seed: 1, user: "orw1563-probes", maxMessages: 2000, survive: true, probeLevers: true, narratorView: false, watch: async ({ sess }) => (sess.live?.week ?? 0) >= 4 });
    expect(r.crashes).toEqual([]);
    for (const move of ["makeDeal", "accuseTie", "exposeSecret"]) expect(r.tried[move] ?? 0, move).toBeGreaterThanOrEqual(want(move));
  }, 900_000);
});
