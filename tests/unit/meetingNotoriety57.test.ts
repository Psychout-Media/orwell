import { describe, it, expect } from "vitest";
import { GameSessionAdapter } from "../../src/adapters/engine/GameSessionAdapter";
import { GameSessionRegistry } from "../../src/composition/registry";
import { PLAYER } from "../../src/domain/ids";
import { deriveNotoriety, type OpenSetSeasonOutcome } from "../../src/engine/notoriety";
import { NOTORIETY } from "../../src/engine/notorietyConstants";

/** ORW-57: the house meetings a player called take a step in their season notoriety. Roles only; step prefix "meeting-notoriety:". */
type Any = any; // eslint-disable-line @typescript-eslint/no-explicit-any
const BASE: OpenSetSeasonOutcome = { placement: 3, castSize: 16, playerCompWins: 1, playerEvictionRoles: [], reachedJury: true, reachedFinalTwo: false, juryVoteShare: 0 };

describe("meeting-notoriety: the pure derivation", () => {
  it("no meetings called changes nothing (byte-identical to today)", () => {
    expect(deriveNotoriety({ ...BASE, meetingsCalled: 0 })).toEqual(deriveNotoriety(BASE));
  });
  it("each meeting called reads as playing hard (competitor up), bounded by the counted cap, and a habit is named in the legend", () => {
    const none = deriveNotoriety(BASE), one = deriveNotoriety({ ...BASE, meetingsCalled: 1 }), many = deriveNotoriety({ ...BASE, meetingsCalled: 50 });
    expect(one.reputation.competitor).toBeGreaterThan(none.reputation.competitor);
    expect(many.reputation.competitor).toBeGreaterThan(one.reputation.competitor);
    expect(many.reputation.competitor, "a habit past the cap adds no more").toBe(deriveNotoriety({ ...BASE, meetingsCalled: NOTORIETY.meetingsCounted }).reputation.competitor);
    expect(many.reputation.competitor).toBeLessThanOrEqual(1);
    expect(one.legendBeats).toEqual(none.legendBeats);
    const strong: OpenSetSeasonOutcome = { ...BASE, placement: 1, reachedFinalTwo: true, juryVoteShare: 0.9, playerCompWins: 4 };
    const earned = deriveNotoriety(strong).legendBeats, withHabit = deriveNotoriety({ ...strong, meetingsCalled: 5 }).legendBeats;
    expect(withHabit.slice(0, earned.length), "an earned beat is never cut for the habit").toEqual(earned.slice(0, NOTORIETY.maxLegendBeats));
    expect(many.legendBeats.some((b) => /calling the whole house together/.test(b))).toBe(true);
    expect(many.legendBeats.length).toBeLessThanOrEqual(NOTORIETY.maxLegendBeats);
  });
});

describe("meeting-notoriety: the season-end record in a played game", () => {
  let n = 0;
  function season() {
    const s = new GameSessionRegistry().sandboxFor(`mn-${++n}`).session as GameSessionAdapter;
    s.setNpcBeliefsEnabled(true);
    s.createCharacter({ playerName: "The Player", seed: 7 });
    const x = s as unknown as Any;
    x.live.playedGame = true;
    return { s, x };
  }
  it("a plea the player called counts in the finished season's outcome and lifts the derived reputation; a season without one is unchanged", () => {
    const quiet = season();
    quiet.x.live.finished = true; quiet.x.live.winner = "npc:other";
    const q = quiet.s.openSetOutcome()!;
    expect(q).not.toHaveProperty("meetingsCalled");

    const { s, x } = season();
    s.resolvePlayerMove({ text: "Everyone, living room. I want to say why I should stay.", meeting: {} });
    expect(x.live.housePleas[0].caller).toBe(PLAYER);
    x.live.finished = true; x.live.winner = "npc:other";
    const o = s.openSetOutcome()!;
    expect(o.meetingsCalled).toBe(1);
    expect(deriveNotoriety(o).reputation.competitor).toBeGreaterThan(deriveNotoriety({ ...o, meetingsCalled: 0 }).reputation.competitor);
  });
  it("an accusation the player called counts too; a game nobody plays records none", () => {
    const { s, x } = season();
    const [a, b] = s.livingIds().filter((id) => id !== PLAYER);
    s.holdHouseMeeting({ caller: PLAYER, accused: a, claim: { kind: "lying-about", subject: a, object: b } });
    expect(x.live.houseMeetings?.some((m: Any) => m.caller === PLAYER)).toBe(true);
    x.live.finished = true; x.live.winner = "npc:other";
    expect(s.openSetOutcome()!.meetingsCalled).toBe(1);
    x.live.playedGame = false;
    expect(s.openSetOutcome()).not.toHaveProperty("meetingsCalled");
  });
  it("a meeting an NPC called is not counted against the player", () => {
    const { s, x } = season();
    const [a, b] = s.livingIds().filter((id) => id !== PLAYER);
    s.holdHouseMeeting({ caller: a, accused: b, claim: { kind: "lying-about", subject: b } });
    expect(x.live.houseMeetings?.length ?? 0).toBeGreaterThan(0);
    x.live.finished = true; x.live.winner = "npc:other";
    expect(s.openSetOutcome()).not.toHaveProperty("meetingsCalled");
  });
});
