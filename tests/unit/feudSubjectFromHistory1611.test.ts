import { describe, it, expect } from "vitest";
import { playMixGame } from "../support/houseMixDriver";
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
    let fromHistory = 0, fromRoutines = 0;
    for (const seed of [8, 11, 3, 5, 2, 1, 4, 6, 7]) { // ORW-1637: strategic groups reseeded the played houses; five seeds no longer reach a history feud, so more are tried
      let sess: Any;
      await playMixGame(seed, 2500, { advanceEvery: 6, stopAtWeek: 8, onStep: (s) => { sess = s; } });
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
    expect(fromHistory, "some feud is about an earlier clash the player saw").toBeGreaterThan(0);
    expect(fromRoutines, "a pair with no history still gets a routine subject").toBeGreaterThan(0);
  }, 1_800_000);
});
