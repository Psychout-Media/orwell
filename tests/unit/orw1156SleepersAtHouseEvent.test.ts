import { advancePremiere } from "../support/premiereAdvance";
import { describe, it, expect, afterEach } from "vitest";
import { GameSessionRegistry } from "../../src/composition/registry";
import { GameSessionAdapter } from "../../src/adapters/engine/GameSessionAdapter";
import { resolvePending } from "../../features/support/answerPending";

/**
 * ORW-1156 - the engine never lists a houseguest as both asleep and present. Rule: a whole-house event (here the premiere's champagne circle) holds the whole house up for its
 * length, as the long night does; nobody turns in through it, and each houseguest's own bedtime takes over again once it ends. The bug: a toast that ran past an early riser's
 * bedtime put them in `asleep` (status, getGameState) while `whereabouts.present` and the narrator's "With you" line still gathered them in the room. Roles only.
 */
afterEach(() => GameSessionAdapter.setTimeOfDayEnabled(null));

type Live = { champagneCircle?: string; nightDepth?: number; bedRush?: { done: boolean } };
const liveOf = (s: GameSessionAdapter): Live => (s as unknown as { live: Live }).live;
let n = 0;

/** A played game with the staged premiere, the bed rush and the per-conversation clock, advanced to the gathered champagne circle. */
function atTheCircle(seed: number): GameSessionAdapter {
  GameSessionAdapter.setTimeOfDayEnabled(true);
  const s = new GameSessionRegistry().sandboxFor(`orw1156-${n++}`).session as GameSessionAdapter;
  s.setPremiereEntrancesEnabled(true);
  s.setBedRushEnabled(true);
  s.setPerConversationClockEnabled(true);
  s.createCharacter({ playerName: "P", seed });
  s.noteMessage({ messageId: "m1" });
  for (let i = 0; i < 80 && s.whereabouts()?.houseEvent?.kind !== "champagne-circle"; i++) {
    const v = advancePremiere(s);
    if (v.pending) resolvePending(v.pending, (req) => void s.submitDecision(req));
  }
  expect(s.whereabouts()?.houseEvent?.kind, "the house is gathered for the toast").toBe("champagne-circle");
  return s;
}

/** The player keeps talking at the toast until the clock is deep into the night (past every early riser's bedtime). */
function talkIntoTheNight(s: GameSessionAdapter, untilHour = 27): void {
  for (let i = 0; i < 400 && (liveOf(s).nightDepth ?? 0) < untilHour; i++) s.advanceClockPerConversation({ proposedHours: 2 });
  expect(liveOf(s).nightDepth ?? 0, "the toast ran deep into the night").toBeGreaterThanOrEqual(untilHour);
  expect(s.whereabouts()?.houseEvent?.kind, "still the toast").toBe("champagne-circle");
}

const ids = (xs: ReadonlyArray<{ id: string }> | undefined): Set<string> => new Set((xs ?? []).map((x) => x.id));

describe("ORW-1156: a whole-house event holds the house up; nobody is both asleep and present", () => {
  for (const seed of [1, 2, 3]) {
    it(`seed ${seed}: whereabouts, getGameState, the status and the "With you" line agree during a late toast`, () => {
      const s = atTheCircle(seed);
      talkIntoTheNight(s);
      const w = s.whereabouts()!;
      const present = ids(w.present);
      const status = s.gameStatus();
      const gs = s.getGameState();
      expect(present.size, "the whole house is gathered").toBeGreaterThan(0);
      for (const [where, asleep] of [["gameStatus", ids(status.asleep)], ["getGameState", ids(gs.asleep)]] as const) {
        const both = [...present].filter((id) => asleep.has(id));
        expect(both, `${where}: nobody gathered at the toast is listed asleep`).toEqual([]);
      }
      expect(ids(gs.whereabouts?.present ?? []), "getGameState carries the same presence").toEqual(present);
      expect(w.counts?.asleep ?? 0, "the asleep headcount agrees").toBe(0);
      // The narrator's "With you" line (momentPrompts) names exactly the gathered house, and the asleep list names none of them.
      const prompt = (s as unknown as { getMomentPrompt(r: object): { systemPrompt: string } }).getMomentPrompt({}).systemPrompt;
      const withYou = /With you: ([^\n]*)\./.exec(prompt)?.[1] ?? "";
      for (const p of w.present) expect(withYou, `"With you" names ${p.id}`).toContain(p.name);
    });
  }

  it("once the toast is released, each houseguest's own bedtime takes over again (the hold ends with the event)", () => {
    const s = atTheCircle(2);
    talkIntoTheNight(s);
    expect(s.gameStatus().asleep ?? []).toEqual([]);
    liveOf(s).champagneCircle = "done"; // the circle's own release (advanceGame's first call after the toast)
    expect(s.whereabouts()?.houseEvent, "no event in session").toBeUndefined();
    const asleep = ids(s.gameStatus().asleep);
    expect(asleep.size, "past bedtime, the early risers turn in once the event is over").toBeGreaterThan(0);
    const present = ids(s.whereabouts()!.present);
    expect([...present].filter((id) => asleep.has(id)), "and the sleepers leave the room's roster").toEqual([]);
  });
});
