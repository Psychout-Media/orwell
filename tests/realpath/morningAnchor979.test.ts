import { describe, it, expect } from "vitest";
import { PLAYER } from "../../src/domain/ids";
import { upBeforeTheCall, type Routine } from "../../src/engine/routines";
import { routineNow } from "../../src/engine/routineLife";
import { NotReached } from "../support/firstSeedWhere";
import { ACTIONS } from "../../src/engine/houseLife";
import { type Stop, playUntil } from "./playedSeason";

/**
 * ORW-979 / spec 0209 slice 7.1: the morning anchor, in a PLAYED season (the scripted talking player on the production runtime; nothing set by hand). The player who wakes before the house's call finds the
 * houseguests who are already up and are early risers by their own routines (`upBeforeTheCall`) keeping their morning routine where it puts them. Nobody is woken for it: the awake set is the same with the
 * anchor on or off, and a houseguest still asleep stays in bed.
 * Measured before the build (seeds 1-6, 124 early-wake turns): an early riser who was up was at a morning routine's place on 21 of 108 turns, mostly still in a bedroom or the hallway. This test on main: 4 of 12.
 * Each sample is a message in the early-morning band, after a house-life stretch in that hour, with an awake early riser outside the player's room whose morning routine needs nobody else. Roles only.
 */
type Sample = { seed: number; day: number; id: string; at: string | undefined; place: string };

const precall = (s: Stop): boolean => {
  const live = s.sess.live;
  const h = live?.nightDepth as number | undefined;
  return !!live && live.playedGame === true && live.timeOfDay === "morning" && h !== undefined && h >= 0 && h < 8 && (live.dayNumber ?? 1) >= 2 && live.lifeHour?.at === s.sess.inGameAbsHour();
};

function sampleNow(s: Stop, seed: number, out: Sample[]): void {
  const live = s.sess.live;
  const awake = s.sess.awakeIds() as Set<string> | null;
  const playerRoom = s.sess.presence?.get(PLAYER);
  for (const id of s.sess.livingIds() as string[]) {
    if (id === PLAYER || (awake && !awake.has(id))) continue;
    const rs = (live.routines?.[id] ?? []) as Routine[];
    if (!upBeforeTheCall(rs)) continue;
    const r = routineNow(rs.filter((x) => x.retiredWeek === undefined), "morning", false, () => 0);
    if (!r || (ACTIONS as Record<string, { partners: { min: number } }>)[r.action]!.partners.min > 0 || r.action === "nap") continue;
    const at = s.sess.presence?.get(id) as string | undefined;
    if (at === playerRoom || at === "diary-room") continue; // the people in the player's room live in the room's own steps; the Diary Room is private
    out.push({ seed, day: live.dayNumber, id, at, place: r.place });
  }
}

describe("the morning anchor in a played season", () => {
  it("the early risers who are up before the call are where their morning routine puts them; nobody is woken for it", async () => {
    const samples: Sample[] = [];
    let wokenBy: string | undefined;
    for (const seed of [4, 6]) {
      const before = samples.length;
      await playUntil(seed, (s) => {
        if (!precall(s)) return false;
        const on = [...((s.sess.awakeIds() as Set<string> | null) ?? [])].sort().join();
        s.sess.setMorningAnchorEnabled(false); // not as shipped: the off arm of the on/off read, switched back on right after
        const off = [...((s.sess.awakeIds() as Set<string> | null) ?? [])].sort().join();
        s.sess.setMorningAnchorEnabled(true);
        if (on !== off) wokenBy ??= `seed ${seed} message ${s.msg}`;
        sampleNow(s, seed, samples);
        return samples.length - before >= 6;
      }, { user: `wf-${seed}`, maxMessages: 1500 }).catch((e: unknown) => { if (!(e instanceof NotReached)) throw e; }); // a season that ends first still gives its samples
    }
    expect(wokenBy, "the anchor never changes who is awake").toBeUndefined();
    expect(samples.length, "positive control: early risers up before the call were found").toBeGreaterThanOrEqual(6);
    const there = samples.filter((x) => x.at === x.place).length;
    console.log(`[ORW-979] early risers at their morning routine place: ${there} of ${samples.length}`);
    expect(there / samples.length, `early risers at their morning routine's place: ${there} of ${samples.length} ${JSON.stringify(samples.filter((x) => x.at !== x.place).slice(0, 4))}`).toBeGreaterThanOrEqual(0.75);
  }, 1_800_000);
});
