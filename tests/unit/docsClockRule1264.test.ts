import { describe, it, expect } from "vitest";
import { readFileSync } from "node:fs";
import { MINUTES_PER_MESSAGE, } from "../../src/engine/sleepConstants";
import { NAP, WALK_MINUTES_PER_ROOM } from "../../src/engine/sleepConstants";
import { HANGOUT } from "../../src/engine/hangOut";

/** ORW-1264 (TC-0.5): the clock rule (P4c: a flat 5 minutes per message, plus engine-charged walking, activities and sleep) is in the decision records, feature 0066 says its felt-minutes text is superseded, and the record's numbers are the engine's. Docs lint. */
const read = (p: string) => readFileSync(p, "utf8");
const ADR = read("docs/decisions/0024-the-game-clock-flat-five-minutes-per-message.md");

describe("TC-0.5 the clock rule is written down", () => {
  it("a decision record carries P4c with its date", () => {
    expect(ADR).toMatch(/P4c/);
    expect(ADR).toContain("2026-11-04");
  });
  it("feature 0066 marks its felt-minutes text and its conversation-duration bullet as superseded by P4c", () => {
    const f = read("docs/features/0066-in-game-time-and-sleep.md");
    const at = f.indexOf("### Extension 6");
    expect(f.slice(at, at + 900)).toMatch(/superseded by P4c/i);
    const dur = f.indexOf("- **Conversation durations");
    expect(f.slice(Math.max(0, dur - 300), dur + 10)).toMatch(/Superseded by P4c/);
  });
  it("the record's numbers are the engine's: 5 minutes a message, the nap range, the hang-out beats", () => {
    expect(MINUTES_PER_MESSAGE).toBe(5);
    expect(ADR).toContain("`MINUTES_PER_MESSAGE` = 5");
    expect(ADR).toContain(`\`WALK_MINUTES_PER_ROOM\` = ${WALK_MINUTES_PER_ROOM}`);
    expect(ADR).toContain(`${NAP.minHours} to ${NAP.maxHours} hours`);
    const beatMax = HANGOUT.beatMinutesBase + HANGOUT.beatMinutesStep * (HANGOUT.beatMinutesChoices - 1);
    expect(ADR).toContain(`up to ${HANGOUT.maxBeats} beats of ${HANGOUT.beatMinutesBase} to ${beatMax} minutes`);
  });
});
