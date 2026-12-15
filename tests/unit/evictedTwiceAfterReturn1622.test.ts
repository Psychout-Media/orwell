import { describe, it, expect } from "vitest";
import { GameSessionAdapter } from "../../src/adapters/engine/GameSessionAdapter";
import { firstSeedWhereSync } from "../support/firstSeedWhere";
import { playToSecondEviction, watchEvictions } from "./evictedTwicePlay";

/**
 * ORW-1622: a houseguest evicted twice in one season. Found in the ORW-1621 measurement (an active player, seed 24): one houseguest left in week 6 and again in week 10.
 * Traced on main, it is the 0025 battle-back: in week 9 the recent jurors competed, the week-6 evictee won and re-entered (their first eviction voided, pulled out of the
 * eviction order, back in the house, a `battle-back` twist fired and a public house event recorded), and week 10's double eviction then took them out again.
 *
 * This STAGED real season pins it. Under the shipped settings a played season rarely gets that far (a scan of seeds 1-30 with the ORW-1621 driver and its 9000-message
 * cap found none: about 7-8 evictions fit in the cap, and the battle-back fires at jury 1-3), so right after `createCharacter` the sealed twist plan is set to fire the
 * battle-back at the first juror with the double eviction armed (`FORCED_PLAN`). The rest is the engine's own play through the session API (a passive player:
 * every pending answered, advance, turn in at night). The watcher only READS after every step and checks that no houseguest is ever evicted a second time unless a
 * battle-back returned them in between: they left the eviction order and joined the house again, in the same step as a newly fired battle-back and its public
 * re-entry event. Roles only.
 */
const HINT = 1; // the first seed whose staged season reaches the returnee's second eviction (seeds 1-5 all do, about 5-11 s each)

describe("a houseguest is evicted a second time only after a battle-back returned them (ORW-1622)", () => {
  it("the second eviction follows a battle-back re-entry: out of the eviction order, back in the house, the twist fired and a public re-entry event recorded", () => {
    GameSessionAdapter.setTimeOfDayEnabled(true);
    // ORW-880: the seed is scanned (hint first), never re-pinned; the scan is bounded (ORW-967: at most 5 seasons).
    const { at } = firstSeedWhereSync((seed, user) => playToSecondEviction(seed, user), { from: 1, to: 5, hint: HINT, sandbox: (seed) => `orw1622-staged-${seed}`, what: "a battle-back returnee evicted again in a staged played season (ORW-1622)" });
    expect(at.unexplained, "no houseguest is evicted again without coming back first").toEqual([]);
    const back = at.returns.filter((r) => r.id === at.reEvicted && r.step >= at.first && r.step <= at.second);
    expect(back.length, "exactly one return between the two evictions").toBe(1);
    expect(back[0]!.twist, "the return is a newly fired battle-back").toBe(true);
    expect(back[0]!.inHouse, "the returnee is back in the house").toBe(true);
    expect(back[0]!.event, "the re-entry is a public event naming the returnee in its witness set").toBe(true);
    expect(at.returns.every((r) => r.twist && r.inHouse), "every return in the season came from a battle-back").toBe(true);
    // one jury seat per returnee: they rejoin the jury, they never hold two seats
    const j = at.jury!;
    expect(j.jurorIds.filter((id) => id === at.reEvicted).length, "the returnee holds exactly one jury seat after the second eviction").toBeLessThanOrEqual(1);
    expect(j.jurorIds.length, "the jury seats are all distinct").toBe(new Set(j.jurorIds).size);
    expect(j.finalJury, "the staged season plays on to the finale").toBeDefined();
    expect(j.ballots, "the finale's ballots were fixed").toBeDefined();
    {
      expect(j.finalJury!.length, "the finale jury has no duplicate juror").toBe(new Set(j.finalJury!).size);
      expect(j.ballots, "one ballot per distinct juror").toBe(new Set(j.finalJury!).size);
    }
  }, 180_000);
});

describe("the evicted-twice watcher reads every eviction, not only voted ones (review of #4340)", () => {
  it("a second eviction with no vote record (the Final HOH's choice at the Final 3) is seen: unexplained without a return, explained after one", () => {
    const a = "npc:1";
    const lone = new Map<string, number[]>(), bad: string[] = [];
    watchEvictions(lone, [], [a], [], bad, 1);
    watchEvictions(lone, [a], [], [], bad, 2); // pulled out of the order
    expect(watchEvictions(lone, [], [a], [], bad, 3)).toBeUndefined();
    // the same id appended again while still in the order (before=[a], now=[a,a]) is a new, unexplained eviction too
    const dup: string[] = [];
    watchEvictions(new Map(), [], [a], [], dup, 1);
    const again = new Map([[a, [1]]]);
    watchEvictions(again, [a], [a, a], [], dup, 2);
    expect(dup.length).toBe(1);
    expect(bad.length, "no return in between: flagged").toBe(1);
    const ok = new Map<string, number[]>(), none: string[] = [];
    watchEvictions(ok, [], [a], [], none, 1);
    const returns = [{ id: a, step: 2, twist: true, event: true, inHouse: true }];
    expect(watchEvictions(ok, [], [a], returns, none, 3)?.reEvicted).toBe(a);
    expect(none).toEqual([]);
  });
});
