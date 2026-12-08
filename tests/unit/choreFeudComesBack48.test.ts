import { describe, it, expect } from "vitest";
import { playMixGame } from "../support/houseMixDriver";

/** ORW-48 slice 1: a quarrel over chores is remembered by the pair, who come back to it; "again" is said only of one the player saw before. Played seasons, roles only. */
type Any = any; // eslint-disable-line @typescript-eslint/no-explicit-any

describe("a chore quarrel comes back (ORW-48)", () => {
  it("the pair's record grows with repeats, and the player is told 'again' only after seeing one", async () => {
    let repeats = 0;
    for (const seed of [8, 11]) {
      let sess: Any;
      await playMixGame(seed, 2500, { advanceEvery: 6, stopAtWeek: 8, onStep: (s) => { sess = s; } });
      const recs = Object.values((sess.live.choreFeuds ?? {}) as Record<string, { n: number; seen: number }>);
      expect(recs.length, `seed ${seed}: quarrels are recorded`).toBeGreaterThan(0);
      repeats += recs.filter((r) => r.n >= 2).length;
      const lines = (sess.record.events() as Any[]).filter((e) => (e.content as string).includes("again, sharper than last time"));
      expect(lines.length, `seed ${seed}`).toBeLessThanOrEqual(recs.reduce((a, r) => a + r.seen, 0));
    }
    expect(repeats, "some pair has it out more than once").toBeGreaterThan(0);
  }, 900_000);
});
