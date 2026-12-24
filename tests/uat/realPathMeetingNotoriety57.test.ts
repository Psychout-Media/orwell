import { describe, it, expect } from "vitest";
import { PLAYER } from "../../src/domain/ids";
import { deriveNotoriety } from "../../src/engine/notoriety";
import { playedGame } from "../support/playedGame";

/**
 * ORW-57 REAL PATH (the BDD Auditor's 12-22 / 12-24 ask): the house meetings a player called count in the FINISHED season's outcome. One season is played through the
 * player's own levers (a message, advance, answer every pending, turn in) to the crown; the player calls the house together once on the way, with the same lever the
 * reading uses (`resolvePlayerMove({ meeting })`). Nothing is set by hand: not `finished`, not the winner, not `playedGame`. The count is read from `openSetOutcome()` at
 * the crown, so a meeting trimmed, lost or never recorded on the real path shows here. A control season, played the same way without the call, carries no count.
 * Mutation check: with the count removed from `openSetOutcome` the meeting season reads 0 and this file fails (run by hand, recorded on the PR). Roles only.
 * HEAVY LANE (tests/uat/realPath*): two played seasons.
 */
const SEED = 7;
const TURNS_BEFORE_CALL = 40;

function crowned(user: string, call: boolean) {
  const g = playedGame({ seed: SEED, user });
  for (let i = 0; i < TURNS_BEFORE_CALL && !(g.s.getGameState() as { finished?: boolean }).finished; i++) g.turn();
  const called = call ? (() => { g.s.resolvePlayerMove({ text: "Everyone, living room. I want to say why I should stay.", meeting: {} }); return true; })() : false;
  g.playToCrown();
  const live = (g.s as unknown as { live: { finished?: boolean; winner?: string; houseMeetings?: Array<{ caller: string }>; housePleas?: Array<{ caller: string }> } }).live;
  return { g, live, called, outcome: g.s.openSetOutcome() };
}

describe("ORW-57 REAL PATH: a meeting the player called reaches the crowned season's outcome", () => {
  const withCall = crowned("mn-real-call", true);
  const without = crowned("mn-real-quiet", false);
  it("the season really reaches its crown (nothing hand-set), and the call was recorded as the player's", () => {
    expect(withCall.live.finished).toBe(true);
    expect(withCall.live.winner).toBeTruthy();
    const mine = [...(withCall.live.houseMeetings ?? []), ...(withCall.live.housePleas ?? [])].filter((m) => m.caller === PLAYER);
    expect(mine.length, "the call is on the record at the crown").toBe(1);
  }, 600_000);
  it("openSetOutcome().meetingsCalled counts it, and the derived reputation lifts with it", () => {
    expect(withCall.outcome).not.toBeNull();
    expect(withCall.outcome!.meetingsCalled).toBe(1);
    expect(deriveNotoriety(withCall.outcome!).reputation.competitor).toBeGreaterThan(deriveNotoriety({ ...withCall.outcome!, meetingsCalled: 0 }).reputation.competitor);
  }, 600_000);
  it("the same season played without the call carries no count", () => {
    expect(without.live.finished).toBe(true);
    expect(without.outcome).not.toBeNull();
    expect(without.outcome).not.toHaveProperty("meetingsCalled");
  }, 600_000);
});
