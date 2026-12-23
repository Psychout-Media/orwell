import { describe, it, expect } from "vitest";
import { playMixGame } from "../support/houseMixDriver";
import { DESIRE } from "../../src/engine/desireClock";

/**
 * ORW-1319 (TC-6.2; ADR 0023 step 6, "feed the living world: approaches"): houseguests come to the player on their own, for their own reasons, several times a game day. An approach is the engine's own record
 * (`noteApproach`, not held back by the same-purpose cap) that a houseguest came to the player, for a closed desire (campaign, plea, probe or check-in; the reason is the public schedule or the houseguest's own plan).
 * Two counts per full game day over several seeds of the house-mix driver (a quiet player, one message a turn): `approaches` (all of them: in the talk or as the stop of a stated wait) and `shown` (the ones that cut
 * into the talk as the `interruption`, the count realPathApproachBrake bounds at 8 a day). Roles only. HEAVY LANE (tests/uat/**): about a minute.
 *
 * Before any per-day rule (2026-12-04, these seeds): 2 to 12 on the days of the nominations, the veto and the veto ceremony; 0 on the eviction day and the next Head of Household's day (the per-week press damping of
 * ORW-709 had used the urge up). Now `DESIRE.perDay` is 3 to 5: under 3 the damping does not apply, at 5 the next one is held back. Measured 2026-12-07: no day over 5 or under 2; the days left at 2 are nomination
 * days early in a stretch, where everyone wants the same thing and the ORW-423 same-purpose cap (two in a row) wins over the floor.
 */
type Sess = { live: { dayNumber?: number; interruption?: { npc: string; desire: string; atHour: number } } };
const SEEDS = [3, 11, 12, 13];
const MIN_STEPS = 40; // a day the player barely played (the premiere day, the day the run stops) is not a full game day
const DESIRES = ["campaign", "plea", "probe", "check-in", "gossip"];

type Day = { seed: number; day: number; approaches: number; shown: number; desires: string[] };
let played: Promise<Day[]> | undefined;
function measure(): Promise<Day[]> {
  played ??= (async () => {
    const days: Day[] = [];
    for (const seed of SEEDS) {
      const per = new Map<number, Map<string, string>>(), shown = new Map<number, Set<string>>(), steps = new Map<number, number>();
      let wrapped = false;
      await playMixGame(seed, 1200, { user: `mixdrv-${seed}`,
        onStep: (sess) => {
          const s = sess as Sess & { noteApproach(npc: string, desire?: string, capped?: boolean, q?: string): void }, d = s.live.dayNumber ?? 0;
          if (!wrapped) { // an approach is the engine's own record that a houseguest came to the player (the conversation tick shows it as the interruption, a stated wait as the stop); a held one (capped) did not reach them
            wrapped = true;
            // ORW-1319: `shown` is what the PLAYER sees: an interruption a conversation tick wrote (each tick deletes the last one first, so one present after the tick is new). A hand-sampled `onStep` read missed most of them.
            const tick = (s as unknown as { advanceClockPerConversation(): void }).advanceClockPerConversation.bind(s);
            (s as unknown as { advanceClockPerConversation(): void }).advanceClockPerConversation = () => { tick(); const it = s.live.interruption; if (it) { const dd = s.live.dayNumber ?? 0; shown.set(dd, (shown.get(dd) ?? new Set()).add(`${it.npc}@${it.atHour}@${shown.get(dd)?.size ?? 0}`)); } };
            const orig = s.noteApproach.bind(s);
            s.noteApproach = (npc, desire, capped, q) => { if (!capped) { const day = s.live.dayNumber ?? 0; per.set(day, (per.get(day) ?? new Map()).set(`${npc}#${per.get(day)?.size ?? 0}`, desire ?? "")); } orig(npc, desire, capped, q); };
          }
          steps.set(d, (steps.get(d) ?? 0) + 1);
        },
      });
      const last = Math.max(...steps.keys());
      for (const [day, n] of steps) if (day >= 2 && day < last && n >= MIN_STEPS) days.push({ seed, day, approaches: per.get(day)?.size ?? 0, shown: shown.get(day)?.size ?? 0, desires: [...(per.get(day)?.values() ?? [])] });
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
    expect(Math.max(...days.map((d) => d.shown)), "the bound a day on the approaches that cut into the talk (the count realPathApproachBrake bounds)").toBeLessThanOrEqual(DESIRE.perDay.max);
    for (const d of days) for (const x of d.desires) expect(DESIRES, "every approach carries a closed desire").toContain(x);
    expect(days.filter((d) => d.approaches >= 2).length / days.length, "most full days have several").toBeGreaterThan(0.5);
  }, 900_000);

  it("a full game day has 3 to 5 approaches, the eviction day and the new Head of Household's day included; never over 5, never under 2", async () => {
    const days = await measure();
    console.log("APPROACH-PER-DAY " + JSON.stringify(days.map((d) => `${d.seed}/${d.day}:shown ${d.shown} recorded ${d.approaches}`)));
    console.log("APPROACH-DESIRES " + JSON.stringify(days.flatMap((d) => d.desires).reduce<Record<string, number>>((m, x) => ({ ...m, [x]: (m[x] ?? 0) + 1 }), {})));
    // ORW-1319: the band is read on what the PLAYER sees (`shown`); the recorded count (`approaches`) is the second line, so a gap between them cannot hide again.
    const outside = days.filter((d) => d.shown < 2 || d.shown > DESIRE.perDay.max);
    expect(outside.map((d) => `${d.seed}/${d.day}:${d.shown}(recorded ${d.approaches})`)).toEqual([]);
    expect(days.filter((d) => d.shown >= DESIRE.perDay.min).length / days.length, "the share of days inside the band, seen by the player").toBeGreaterThan(0.85);
    expect(days.some((d) => d.desires.includes("gossip")), "some houseguest came with something they had heard").toBe(true);
  }, 900_000);
});
