import { describe, it, expect } from "vitest";
import { playedGame } from "../support/playedGame";

/**
 * ORW-702 through the real path (no state set by hand): in a played house of strangers, the first weeks are for getting to know people. Pooled over played seasons, the house-life scenes of weeks 1-3 are mostly NOT
 * conflict (no stranger pair is "disliked" just for being strangers) and bonding is at least as common as conflict by a wide margin. With the friction line back at 0.45 (every stranger pair under it), the early
 * chore-fight share reads 3.7% (against 1.2% with the baseline line), conflict 14.4% (against 11.7%), over eight seeds. Roles only.
 */
type Any = any; // eslint-disable-line @typescript-eslint/no-explicit-any
const SEEDS = (process.env.RP702B_SEEDS ?? "1,2,3,4,5,6,7,8").split(",").map(Number);

describe("ORW-702 - strangers bond before they fight (played)", () => {
  it("in weeks 1-3 conflict stays low and bonding is at least twice it", () => {
    let conflict = 0, bonding = 0, chore = 0, n = 0;
    for (const seed of SEEDS) {
      const g = playedGame({ seed, user: `rp702b-${seed}` });
      const s = g.s as Any;
      let seen = 0;
      for (let i = 0; i < 900; i++) {
        const week = (s.snapshot().live?.week as number | undefined) ?? 1;
        if (week >= 4) break;
        const v = g.turn();
        const events: Any[] = s.record.events();
        for (const e of events.slice(seen)) { if (!e.houseLife) continue; n++; if (e.houseLife.action === "chore-fight") chore++; if (e.type === "conflict") conflict++; else if (e.type === "bonding") bonding++; }
        seen = events.length;
        if (v.finished) break;
      }
    }
    expect(n, "scenes were played").toBeGreaterThan(300);
    const c = (100 * conflict) / n, b = (100 * bonding) / n;
    const cf = (100 * chore) / n;
    expect(cf, `chore fights between housemates ${cf.toFixed(1)}% of scenes (${chore} of ${n}); with the friction line at 0.45 every stranger pair is "disliked" and this reads 3.7% (8 pooled seeds; 1.2% with the baseline line, the bound sits between them)`).toBeLessThanOrEqual(2.4);
    expect(c, `conflict share ${c.toFixed(1)}% (${conflict} of ${n})`).toBeLessThanOrEqual(13);
    expect(b, `bonding ${b.toFixed(1)}% against conflict ${c.toFixed(1)}%: bonding is at least twice conflict`).toBeGreaterThanOrEqual(2 * c);
  }, 1_200_000);
});
