import { describe, it, expect } from "vitest";
import { playMixGame } from "../support/houseMixDriver";

/**
 * ORW-1319 (TC-6.2; ADR 0023 step 6, "feed the living world: approaches"): houseguests come to the player on their own, for their own reasons, several times a game day. A houseguest's approach is the
 * `interruption` the desire clock writes (a public name and a closed desire: campaign, plea, probe or check-in; the reason is the public schedule or the houseguest's own plan). Played seasons (the house-mix
 * driver, a quiet player, one message a turn): count the DISTINCT approaches shown per game day, over the full days of several seeds. Roles only. HEAVY LANE (tests/uat/**): about a minute.
 *
 * Measured 2026-12-04 (seeds 3, 11, 12, 13; 45 full days): 2 to 7 approaches on the days of the nominations, the veto and the veto ceremony; none at all on the eviction day and the next Head of Household's
 * day (the per-week press damping of ORW-709 has used up the urge by then); the mean is about 2.2 a day. So the rate is allowed and bounded but not guaranteed: the last test states the card's target and is
 * marked `fails` until the gap is closed (a fix that stays under the bound of 8 a day needs an owner ruling on the damping).
 */
type Sess = { live: { dayNumber?: number; interruption?: { npc: string; desire: string; atHour: number } } };
const SEEDS = [3, 11, 12, 13];
const MIN_STEPS = 40; // a day the player barely played (the premiere day, the day the run stops) is not a full game day
const DESIRES = ["campaign", "plea", "probe", "check-in"];

type Day = { seed: number; day: number; approaches: number; desires: string[] };
let played: Promise<Day[]> | undefined;
function measure(): Promise<Day[]> {
  played ??= (async () => {
    const days: Day[] = [];
    for (const seed of SEEDS) {
      const per = new Map<number, Map<string, string>>(), steps = new Map<number, number>();
      await playMixGame(seed, 1200, { user: `mixdrv-${seed}`,
        onStep: (sess) => {
          const s = sess as Sess, d = s.live.dayNumber ?? 0;
          steps.set(d, (steps.get(d) ?? 0) + 1);
          const it = s.live.interruption;
          if (it) per.set(d, (per.get(d) ?? new Map()).set(`${it.npc}@${it.atHour}`, it.desire));
        },
      });
      const last = Math.max(...steps.keys());
      for (const [day, n] of steps) if (day >= 2 && day < last && n >= MIN_STEPS) days.push({ seed, day, approaches: per.get(day)?.size ?? 0, desires: [...(per.get(day)?.values() ?? [])] });
    }
    return days;
  })();
  return played;
}

describe("how often houseguests approach the player, per game day (played)", () => {
  it("approaches happen on most game days, each for a closed reason, and never more than the bound a day", async () => {
    const days = await measure();
    expect(days.length, "non-vacuous: several full days were played").toBeGreaterThanOrEqual(30);
    const total = days.reduce((a, d) => a + d.approaches, 0);
    expect(total / days.length, "the mean a full game day").toBeGreaterThanOrEqual(2);
    expect(Math.max(...days.map((d) => d.approaches)), "the bound a day").toBeLessThanOrEqual(8);
    for (const d of days) for (const x of d.desires) expect(DESIRES, "every approach carries a closed desire").toContain(x);
    expect(days.filter((d) => d.approaches >= 2).length / days.length, "most full days have several").toBeGreaterThan(0.5);
  }, 900_000);

  it.fails("every full game day has at least two approaches (the card's target; the eviction day and the next Head of Household's day have none today)", async () => {
    const short = (await measure()).filter((d) => d.approaches < 2);
    expect(short.map((d) => `${d.seed}/${d.day}:${d.approaches}`)).toEqual([]);
  }, 900_000);
});
