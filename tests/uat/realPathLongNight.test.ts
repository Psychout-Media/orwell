import { describe, it, expect } from "vitest";
import { restDeficitForDepth } from "../../src/engine/timeOfDay";
import { playerNightDeficit } from "../../src/engine/liveSeason";
import { bootNatural, playNight, type Any } from "../support/longNightPlay";
import { firstSeedsWhereSync, firstSeedWhereSync, NotReached, type SeedScan } from "../support/firstSeedWhere";

/**
 * ORW-696 (B2-2 + B2-3): the double-eviction long night, in a PLAYED season whose own sealed plan arms it (ORW-812: before, the plan was re-armed by hand at 12 houseguests). ADR 0006:
 * nobody can turn in on that night, so (B2-2) nobody in the house goes to bed during it, and (B2-3) the hours it forced awake are charged to no one. The seasons are scanned (ORW-1645:
 * whether a season's own sealed plan arms the double eviction, and whether the player is still in the house when it fires, are the season's; no hint, a season that does not get
 * there is skipped): B2-2 needs two such seasons, each with an early sleeper whose ordinary bedtime falls inside that night; B2-3 one whose forced night crosses midnight. The hidden
 * rest numbers are read from internals and never cross to a player surface.
 * HEAVY LANE (tests/uat/**, the `real-path` leg): about 45 seconds of play per season on the runner. Roles only.
 */
function playLate(seed: number, hour: number, sandbox: string, onRow?: (s: Any, row: Any) => void): { s: Any; fired: boolean } {
  const s = bootNatural(seed, true, sandbox);
  if (!s.live?.twistPlan?.doubleEvictionArmed) throw new NotReached(`seed ${seed}: the season's sealed plan arms no double eviction`); // a read of the season's own plan: nothing to play
  let k = 0, started = false;
  const r = playNight(s, (row) => {
    if (row.twist !== "running" && row.beat === "eviction" && !started && hour > 0 && s.live.active.length <= s.live.twistPlan.doubleEvictionAtActive + 1) {
      for (let i = 0; i < 80 && (s.live.nightDepth ?? 0) < hour; i++) s.noteMessage({ messageId: `l${k++}` }); // the player lingers (their own messages) before the night begins
    }
    if (row.twist === "running") started = true;
    onRow?.(s, row);
    return false;
  });
  if (!r.fired) throw new NotReached(`seed ${seed}: the double eviction never fired`);
  if (s.live.evictionOrder.includes("player")) throw new NotReached(`seed ${seed}: the player was out of the house when the double eviction fired`);
  return { s, fired: r.fired };
}
/** Seeds 1..40, each in its own fixed sandbox; a season that arms no double eviction is skipped at its first read, so the scan's seasons are mostly the ones that fire. */
const SCAN: SeedScan = { from: 1, to: 40, sandbox: (seed) => `ln-natural-${seed}-on`, wide: { maxSeasons: 40, budgetMs: 1_500_000, reason: "a double eviction fires with the player still in the house in a minority of seasons; a season whose sealed plan arms none is skipped at its first read" } };

describe("ORW-696 the double-eviction long night in a played season: nobody turns in, nobody pays for it", () => {
  it("B2-2: no houseguest is asleep at any point while the long night runs, though on ordinary nights someone is asleep by those hours", () => {
    const found = firstSeedsWhereSync(2, (seed, sandbox) => {
      let running = 0, from = Infinity, to = -Infinity; const asleep: string[] = []; const ordinary: Array<{ hour: number; asleep: number }> = [];
      const { s, fired } = playLate(seed, 0, sandbox, (s, row) => {
        const awake = s.awakeIds() as Set<string> | null;
        const down = awake ? (s.live.active as string[]).filter((id) => id !== "player" && !awake.has(id)) : [];
        if (row.twist === "running") { running++; from = Math.min(from, row.hour); to = Math.max(to, row.hour); for (const id of down) asleep.push(`${row.i}:${id}`); }
        else ordinary.push({ hour: row.hour, asleep: down.length });
      });
      // non-vacuous: an early sleeper is down by these hours on an ordinary night of this season (the precondition)
      if (!ordinary.some((o) => o.hour >= from && o.hour <= to && o.asleep > 0)) return undefined;
      return { s, fired, running, asleep };
    }, { ...SCAN, what: "a double eviction with the player in the house and an early sleeper whose ordinary bedtime falls inside that night" });
    for (const { seed, at: { s, fired, running, asleep } } of found) {
      expect(fired, `seed ${seed}`).toBe(true);
      expect(s.live.evictionOrder.includes("player"), "the player is in the house for the night").toBe(false);
      expect(running).toBeGreaterThan(10);
      expect(asleep, `seed ${seed}: someone turned in during the long night`).toEqual([]);
    }
  }, 1_800_000);

  it("B2-3: a night that ran past midnight is waived for the player and the house alike", () => {
    const { at: { s, fired } } = firstSeedWhereSync((seed, sandbox) => {
      const late = playLate(seed, 23, sandbox);
      return (late.s.live.nightDepth as number) > 24 ? late : undefined; // the forced night crossed midnight (the precondition)
    }, { ...SCAN, what: "a double eviction night, the player in the house, that runs past midnight" });
    expect(fired).toBe(true);
    const endHour = s.live.nightDepth as number;
    expect(s.live.longNightForcedHours, "the night's forced hours are recorded").toBeGreaterThan(2);
    const forced = s.live.longNightForcedHours as number;
    const v = s.turnIn(); // the player's own bedtime the moment the night ends
    expect(v.held).toBeUndefined();
    const startHour = endHour - forced;
    expect(s.live.lastSleepDepth, "the stamp is the hour the night began (the player's own lingering), not the hour it ended").toBeCloseTo(startHour, 6);
    expect(s.live.longNightForcedHours, "cleared once the night is slept").toBeUndefined();
    const player = s.restDeficitOf("player") as number;
    expect(player, "less than the charge the late-hour stamp used to bank").toBeLessThan(restDeficitForDepth(endHour));
    expect(playerNightDeficit(s.live), "tonight's debt is exactly the pre-night lingering").toBeCloseTo(restDeficitForDepth(startHour), 6);
    for (const id of s.live.active.filter((x: string) => x !== "player")) expect(s.restDeficitOf(id) as number, "an NPC's debt reads the same waived night end").toBeLessThanOrEqual(player + 1e-9);
  }, 1_800_000);

  it("B2-3 control: hours the player chooses to stay up AFTER the night still cost them", () => {
    const { at: { s } } = firstSeedWhereSync((seed, sandbox) => playLate(seed, 23, sandbox), { ...SCAN, what: "a double eviction night with the player in the house" });
    for (let i = 0; i < 6; i++) s.noteMessage({ messageId: `after${i}` });
    const lingered = s.live.nightDepth as number;
    s.turnIn();
    expect(s.restDeficitOf("player") as number).toBeGreaterThanOrEqual(0);
    if (lingered > 29) expect(s.restDeficitOf("player") as number).toBeGreaterThan(0);
  }, 1_800_000);
});
