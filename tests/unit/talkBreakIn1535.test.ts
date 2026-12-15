import { describe, it, expect } from "vitest";
import { DESIRE } from "../../src/engine/desireClock";
import { boldnessOf, breaksIn } from "../../src/engine/talkWalkIn";

/** ORW-1535: who breaks in on the player's private word, by who they are and how pressing their want is (the pure rule; the played-season proof is tests/realpath/talkBreakIn1535.test.ts). Roles only. */
const BOLD = { archetype: "hothead", strategyStyle: "aggressive" };
const TIMID = { archetype: "peacemaker", strategyStyle: "loyal" };
const sheet = (c: { archetype: string; strategyStyle: string }, urgency: number, threat = 0.3) => ({ urgency, threshold: DESIRE.threshold, boldness: boldnessOf(c.archetype, c.strategyStyle), threat });
const PRESSING = DESIRE.threshold + 0.9; // a nominee's plea on eviction day
const MILD = DESIRE.threshold + 0.05;

describe("breaking in on a private word", () => {
  it("at the same pressing urgency a bold houseguest breaks in and a timid one waits", () => {
    expect(boldnessOf(BOLD.archetype, BOLD.strategyStyle)).toBeGreaterThan(boldnessOf(TIMID.archetype, TIMID.strategyStyle) + 0.6);
    for (const j of [-0.04, 0, 0.04]) {
      expect(breaksIn(sheet(BOLD, PRESSING), j)).toBe(true);
      expect(breaksIn(sheet(TIMID, PRESSING), j)).toBe(false);
    }
  });
  it("a mild want does not push a middling houseguest in, a pressing one does; feeling threatened by the two pushes further", () => {
    const mid = { archetype: "mastermind", strategyStyle: "strategic" };
    expect(breaksIn(sheet(mid, MILD))).toBe(false);
    expect(breaksIn(sheet(mid, PRESSING))).toBe(true);
    const floater = { archetype: "floater", strategyStyle: "strategic" };
    expect(breaksIn(sheet(floater, MILD, 0.3))).toBe(false);
    expect(breaksIn(sheet(floater, MILD, 1))).toBe(false);
    expect(breaksIn(sheet(floater, PRESSING, 1))).toBe(true);
  });
  it("monotone: more urgency, boldness or threat never turns a break-in into a wait", () => {
    for (let b = 0; b <= 1; b += 0.1) for (let u = DESIRE.threshold; u < 2; u += 0.1) for (let t = 0; t <= 1; t += 0.1) {
      const s = { urgency: u, threshold: DESIRE.threshold, boldness: b, threat: t };
      if (!breaksIn(s)) continue;
      expect(breaksIn({ ...s, urgency: u + 0.1 })).toBe(true);
      expect(breaksIn({ ...s, boldness: Math.min(1, b + 0.1) })).toBe(true);
      expect(breaksIn({ ...s, threat: Math.min(1, t + 0.1) })).toBe(true);
    }
  });
});
