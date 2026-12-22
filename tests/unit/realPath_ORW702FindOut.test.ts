import { describe, it, expect } from "vitest";
import { playedGame } from "../support/playedGame";

/**
 * ORW-702 through the real path (no state set by hand): in a played house of strangers, finding something out about a stranger means asking them. Pooled over played seasons, "fish" (asking third parties about someone) is a
 * small share of the house-life scenes of weeks 1-3, and the asking-directly scene (a bonding scene with the target) takes its place. Roles only.
 */
type Any = any; // eslint-disable-line @typescript-eslint/no-explicit-any
const SEEDS = (process.env.RP702F_SEEDS ?? "1,2,3,4,5,6,7,8").split(",").map(Number);

describe("ORW-702 - find-out asks the stranger first (played)", () => {
  it("in weeks 1-3 asking third parties (fish) is a small share of the scenes", () => {
    let fish = 0, n = 0;
    for (const seed of SEEDS) {
      const g = playedGame({ seed, user: `rp702f-${seed}` });
      const s = g.s as Any;
      let seen = 0;
      for (let i = 0; i < 900; i++) {
        const week = (s.snapshot().live?.week as number | undefined) ?? 1;
        if (week >= 4) break;
        const v = g.turn();
        const events: Any[] = s.record.events();
        for (const e of events.slice(seen)) { if (!e.houseLife) continue; n++; if (e.houseLife.action === "fish") fish++; }
        seen = events.length;
        if (v.finished) break;
      }
    }
    expect(n, "scenes were played").toBeGreaterThan(300);
    const f = (100 * fish) / n;
    expect(f, `fish share ${f.toFixed(1)}% (${fish} of ${n})`).toBeLessThanOrEqual(4.1); // eight pooled played seeds (about 7,300 scenes) read 3.4% with the rule and 4.7% without it; the bound sits between them
  }, 1_200_000);
});
