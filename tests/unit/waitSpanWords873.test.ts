import { describe, it, expect, afterEach } from "vitest";
import { spanWords } from "../../src/engine/spanWords";
import { playerTurnIn, type LiveSeasonState } from "../../src/engine/liveSeason";
import { GameSessionRegistry } from "../../src/composition/registry";
import { GameSessionAdapter } from "../../src/adapters/engine/GameSessionAdapter";
import { resolvePending } from "../../features/support/answerPending";

/**
 * ORW-873: a 150-minute wait was narrated as "half an hour" when the narrator was handed "150 in-game minutes". The engine now tells every span in plain words from ONE helper:
 * long spans in hours ("two and a half hours"), short ones in minutes. The old wording ("2 hours 30 minutes", "8 hours") fails these pins. Also: each turn-in records the bed and
 * wake hour (the card's turnIn telemetry leftover), so a wake that looks wrong in play can be read back. Roles only.
 */
describe("spanWords: one helper, long spans in hours, short ones in minutes", () => {
  it("150 minutes is two and a half hours", () => { expect(spanWords(150)).toBe("two and a half hours"); });
  it("90 minutes is an hour and a half", () => { expect(spanWords(90)).toBe("an hour and a half"); });
  it("45 minutes stays minutes", () => { expect(spanWords(45)).toBe("45 minutes"); });
  it("30 minutes stays minutes (never 'half an hour' for a shorter or longer span)", () => { expect(spanWords(30)).toBe("30 minutes"); });
  it("8 hours is eight hours", () => { expect(spanWords(480)).toBe("eight hours"); });
  it("an hour, odd remainders, beat-length fractions and junk", () => {
    expect(spanWords(60)).toBe("an hour");
    expect(spanWords(75)).toBe("an hour and 15 minutes");
    expect(spanWords(165)).toBe("two hours and 45 minutes");
    expect(spanWords(148.7)).toBe("two and a half hours"); // rounded to the nearest 5 minutes
    expect(spanWords(0)).toBe("1 minute");
    expect(spanWords(Number.NaN)).toBe("1 minute");
  });
});

describe("hangOut tells the narrator its span in words", () => {
  afterEach(() => GameSessionAdapter.setTimeOfDayEnabled(false));
  it("a stated 150-minute wait that runs its length comes back as 'two and a half hours'", () => {
    GameSessionAdapter.setTimeOfDayEnabled(true);
    let checked = 0;
    for (const seed of [3, 5, 8, 11]) {
      const s = new GameSessionRegistry().sandboxFor(`ws873-${seed}`).session as GameSessionAdapter;
      s.createCharacter({ playerName: "P", seed });
      s.setDesireClockEnabled(false); s.setWantMovementEnabled(false); s.setMorningApproachEnabled(false); s.setMoodApproachEnabled(false); s.setApproachMemoryEnabled(false); s.setNpcTellsEnabled(false);
      s.setPerConversationClockEnabled(true);
      s.setHangOutEnabled(true);
      let ready = false;
      for (let i = 0; i < 600 && !ready; i++) {
        const v = s.advanceGame();
        if (v.pending) resolvePending(v.pending, (req) => void s.submitDecision(req));
        const st = s.getGameState() as { daySchedule?: { due: boolean }; pending?: unknown };
        ready = st.daySchedule?.due === false && !st.pending && ((s.snapshot() as unknown as { live: { dayNumber?: number } }).live.dayNumber ?? 1) >= 2;
      }
      if (!ready) continue;
      const r = s.hangOut({ maxMinutes: 150 });
      expect(r.ok).toBe(true);
      expect(r.spanWords).toBe(r.minutes > 0 ? spanWords(r.minutes) : undefined); // the view's words are the helper's, whatever stopped the wait; none when no time passed
      if (r.stopReason === "max-beats" && r.minutes === 150) { expect(r.spanWords).toBe("two and a half hours"); checked++; }
    }
    expect(checked).toBeGreaterThan(0);
  });
});

describe("turnIn records the bed and wake hour", () => {
  const at = (hour: number): LiveSeasonState => ({ nightDepth: hour, timeOfDay: "night", beat: "veto-competition", evictionOrder: [], dayNumber: 4 } as unknown as LiveSeasonState);
  it("an evening bed at 9pm logs bed 21 and wake 5 (bed + 8h)", () => {
    const s = at(21);
    playerTurnIn(s, "player");
    expect(s.turnInLog).toEqual([{ day: 4, bedHour: 21, wakeHour: 5 }]);
  });
  it("a bed after midnight logs the 8am wake, and each night appends (never overwrites)", () => {
    const s = at(25);
    playerTurnIn(s, "player");
    s.nightDepth = 23;
    playerTurnIn(s, "player");
    expect(s.turnInLog).toEqual([{ day: 4, bedHour: 25, wakeHour: 8 }, { day: 4, bedHour: 23, wakeHour: 7 }]);
  });
  it("review of #4321: a turn-in before the clock runs (no nightDepth) logs no night", () => {
    const s = { timeOfDay: "night", beat: "veto-competition", evictionOrder: [], dayNumber: 1 } as unknown as LiveSeasonState;
    playerTurnIn(s, "player");
    expect(s.turnInLog).toBeUndefined();
  });
});
