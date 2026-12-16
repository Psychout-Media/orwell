import { describe, it, expect } from "vitest";
import { playMixGame } from "../support/houseMixDriver";
import { seedScanReversed } from "../support/firstSeedWhere";
import { historySubject } from "../../src/engine/choreFeud";

/**
 * ORW-1611 (Coordinator ruling 12-14): a pair's chore feud is about what really happened between the two (their last real clash, slight or betrayal the player saw), and only without such a history
 * about their routines. Played seasons through the real orchestrator; roles only.
 */
type Any = any; // eslint-disable-line @typescript-eslint/no-explicit-any

describe("the feud subject comes from the pair's own history first (ORW-1611)", () => {
  it("is written from the clash's own kind and room, with no table", () => {
    expect(historySubject({ kind: "conflict", place: "living-room" })).toBe("the conflict they already had in the living room");
    expect(historySubject({ kind: "betrayal" })).toBe("the betrayal they already had");
  });

  it("on played seasons a pair that clashed in front of the player quarrels about THAT clash; a pair with no history keeps its routines", async () => {
    let fromHistory = 0, fromRoutines = 0, played = 0;
    // ORW-1645 pattern: play seasons in a fixed order until BOTH kinds of feud have shown, count only what a season reaches, and fail only on "never reached" at the bound.
    // (A hard-picked seed list broke every time a gameplay change reseeded the played houses.)
    const ORDER = [8, 11, 3, 5, 2, 1, 4, 6, 7, 9, 10, 12, 13, 14, 15, 16], BOUND = 14;
    const SEEDS = seedScanReversed() ? [...ORDER].reverse() : ORDER; // ORW-1645: the reversed nightly checks this scan too
    for (const seed of SEEDS) {
      if ((fromHistory > 0 && fromRoutines > 0) || played >= BOUND) break;
      let sess: Any;
      await playMixGame(seed, 2500, { advanceEvery: 6, stopAtWeek: 8, onStep: (s) => { sess = s; } });
      played++;
      const events = sess.record.events() as Any[];
      for (const [key, r] of Object.entries((sess.live.choreFeuds ?? {}) as Record<string, { subject?: string; fromHistory?: true; picks?: string[] }>)) {
        const [a, b] = key.split("|");
        if (r.fromHistory) {
          fromHistory++;
          const earlier = events.filter((e) => !e.hidden && e.witnessSet.includes(a) && e.witnessSet.includes(b) && ((e.interactionKind ?? e.type) === "conflict" || (e.interactionKind ?? e.type) === "betrayal"));
          expect(earlier.length, `seed ${seed}: the clash the subject names is on record and was seen`).toBeGreaterThan(0);
          expect(r.subject, `seed ${seed}: the subject says it was an earlier one`).toContain("they already had");
        } else {
          fromRoutines++;
          expect(r.picks, `seed ${seed}: no history, so the routine picks are kept`).toBeDefined();
        }
      }
    }
    expect(fromHistory, `some feud is about an earlier clash the player saw (never reached in ${played} seasons)`).toBeGreaterThan(0);
    expect(fromRoutines, `a pair with no history still gets a routine subject (never reached in ${played} seasons)`).toBeGreaterThan(0);
  }, 1_800_000);
});
