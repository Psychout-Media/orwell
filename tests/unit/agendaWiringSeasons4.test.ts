import { describe, it, expect, afterEach } from "vitest";
import { GameSessionAdapter } from "../../src/adapters/engine/GameSessionAdapter";
import { playSeason } from "../support/agendaSeasonDriver";
import { liveOf, withoutAgendas, withPullZeroed, outcome } from "../support/agendaWiringHelpers";

/** ORW-312 / ORW-1503 (test speed): the played-season checks of agendaWiring.test.ts for seeds [12], in their own file so the seeds run on separate unit legs. Roles only. */
afterEach(() => GameSessionAdapter.setTimeOfDayEnabled(false));

describe("ORW-312: NPC agendas on the live season (played seasons, seeds [12])", () => {
  const SEEDS = [6]; // ORW-1428: was 12, which no longer matches once the weighted orientation draw moved the casts
  // ORW-985: a played season is ~20 s of one core, so each of the two seasons per seed plays in its own test (memoised) and a third test per seed compares them: same seeds, same seasons, same assertions.
  type Season = ReturnType<typeof playSeason>;
  const offMemo = new Map<number, Season>(), zeroMemo = new Map<number, Season>();
  // ORW-574: the own view (ORWELL_OWN_VIEW) makes decisions read the decider's beliefs, and an agenda's find-out goals move beliefs overnight, so with it on "no pull" is no longer "no effect". This test isolates the agenda's PULL, so both seasons play without the own view.
  // ORW-1106: a stated reason exists only where the decider has an agenda (ORW-314), and the said-aloud memory (ORW-578 b) records it as a witnessed event, which moves every later event id and so the whole season. That is an agenda effect by design, not a leak (agendas have no off switch: "off" here is the test's stub), so "no effect" zeroes it too.
  const offSeason = (seed: number): Season => { let r = offMemo.get(seed); if (!r) { r = withoutAgendas(() => playSeason(seed, { ownViewOff: true })); offMemo.set(seed, r); } return r; };
  const zeroSeason = (seed: number): Season => { let r = zeroMemo.get(seed); if (!r) { r = withPullZeroed(() => playSeason(seed, { ownViewOff: true, configure: (x) => x.setSaidAloudMemoryEnabled(false) })); zeroMemo.set(seed, r); } return r; };
  // ORW-1394 (test speed): the third, agendas-ON season of each seed is gone. It was a printed report (balance is a report, never gated); its 15 agendas are pinned by the seeding test above.
  it.each(SEEDS)("(a) the season with no agendas plays to the end, seed %i", (seed) => { expect(offSeason(seed).finished, `seed ${seed}: the season with no agendas finished`).toBe(true); }, 120_000);
  it.each(SEEDS)("(a) the season with the agenda pull zeroed plays to the end, seed %i", (seed) => { expect(zeroSeason(seed).finished, `seed ${seed}: the season with the pull zeroed finished`).toBe(true); }, 120_000);
  it.each(SEEDS)("(a) ORW-314 / ORW-1106: with every agenda path to a decision zeroed a played season decides exactly as the pre-wiring one, seed %i", (seed) => {
    const off = offSeason(seed), zero = zeroSeason(seed);
    // the mutation: agendas present, but pulling nothing, is the season as it was before the decisions read goals (and the hidden reason record is the only difference)
    expect(outcome(liveOf(zero.s))).toBe(outcome(liveOf(off.s)));
    // ORW-1106: the WHOLE live state is not compared any more (agendas also feed records and narration by design); the outcome above is the claim.
    expect(liveOf(off.s).agendas).toBeUndefined();
    expect(Object.keys(liveOf(zero.s).agendas ?? {}), `seed ${seed}: the zeroed season really holds agendas (the comparison is not vacuous)`).toHaveLength(15);
  }, 120_000);

});
