import { describe, it, expect } from "vitest";
import { playedGame } from "../support/playedGame";

/**
 * ORW-702, reached by PLAYING whole seasons (no state set by hand): once the weeks pile up, a saturated house (revenge and get-them-out goals) leaves less of the hour to ordinary life, which is where most of the bonding is.
 * Pooled over four played seasons, the house-life scenes of weeks 4 and on are at most a stated share wedge-driving (the largest single goal step; 11.5% at ceiling 0.55, 14.1% at 0.6). Roles only.
 */
type Any = any; // eslint-disable-line @typescript-eslint/no-explicit-any
const SEEDS = (process.env.RP702L_SEEDS ?? "1,2,3,4").split(",").map(Number);
const FROM_WEEK = 4;

describe("ORW-702 - goal steps leave ordinary life its hours in a played season", () => {
  it("the weeks 4+ house-life scenes are at most a stated share wedge-driving", () => {
    let n = 0, wedge = 0;
    for (const seed of SEEDS) {
      const g = playedGame({ seed, user: `rp702l-${seed}` });
      const s = g.s as Any;
      let seen = 0;
      for (let i = 0; i < 20_000; i++) {
        const v = g.turn();
        const week = (s.snapshot().live?.week as number | undefined) ?? 1; // read after the turn: the week the turn's own scenes happened in
        const events: Any[] = s.record.events();
        if (week >= FROM_WEEK) for (const e of events.slice(seen)) { if (!e.houseLife) continue; n++; if (e.houseLife.action === "drive-a-wedge") wedge++; }
        seen = events.length;
        if (v.finished) break;
      }
    }
    expect(n, "scenes were played").toBeGreaterThan(300);
    const w = (100 * wedge) / n;
    expect(w, `wedge-driving share of the weeks 4+ house-life scenes ${w.toFixed(1)}% (${wedge} of ${n}); 11.5% with the goal-hour ceiling at 0.55, 14.1% at 0.6 (seeds 1-4 pooled)`).toBeLessThanOrEqual(12.7);
  }, 3_000_000);
});
