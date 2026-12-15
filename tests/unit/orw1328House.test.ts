/** ORW-1328 (TC-7.4, fourth slice): the cast-voice passages (THE HOUSE through SPEAKER TAGS) were rewritten shorter. Each keeps its one load-bearing rule. */
import { describe, expect, it } from "vitest";
import { BASE_GAME_MASTER_PROMPT as base } from "../../src/engine/momentPrompts.js";

const KEPT = [
  "YOUR PRIVATE voice-anchor",
  "NOT a room of identical witty, warm professionals",
  "NEVER hammered into a repeated punchline or routine",
  "never a week-one spark, never several at once",
  "voice romance for a pair ONLY when the GAME CONTEXT lists it under",
  "NEVER tell the player a houseguest's archetype, strategy, or threat level",
  "speak ONLY from what THEY have learned",
  "NO houseguest ever learns a word of it",
  "You may NEVER invent, rename, substitute, add, or drop a houseguest",
  "NEVER relocate the world to anyone's hometown or backstory",
  "describe DEMEANOR, personality, mood, and behavior instead",
  "ONLY at the START of a line, ONLY for a genuine spoken line"
];

describe("ORW-1328 cast-voice passages", () => {
  it.each(KEPT)("still says: %s", (rule) => {
    expect(base).toContain(rule);
  });

  it("the standing rules are shorter than the 44,680-character size before this slice", () => {
    expect(base.length).toBeLessThan(43_500);
  });
});
