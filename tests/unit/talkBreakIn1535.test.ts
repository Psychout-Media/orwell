import { describe, it, expect } from "vitest";
import { DESIRE } from "../../src/engine/desireClock";
import { TALK_BREAK_IN, boldnessOf, breaksIn, type BreakInSheet } from "../../src/engine/talkWalkIn";

/** ORW-1535: who breaks in on the player's private word, by who they are and how pressing their want is (the pure rule; the played-season proof is tests/realpath/talkBreakIn1535.test.ts). Roles only. */
const BOLD = { archetype: "hothead", strategyStyle: "aggressive" };
const TIMID = { archetype: "peacemaker", strategyStyle: "loyal" };
type Who = { archetype: string; strategyStyle: string };
const sheet = (c: Who, urgency: number, threat = 0.3) => ({ urgency, threshold: DESIRE.threshold, boldness: boldnessOf(c.archetype, c.strategyStyle), threat });
const PRESSING = DESIRE.threshold + 0.9; // a nominee's plea on eviction day
const MILD = DESIRE.threshold + 0.05;
/** The keyed jitter the session passes is ((h % 1000) / 1000 - 0.5) * TALK_BREAK_IN.jitter: an even sweep of the same range is the fixed sample of draws. */
const DRAWS = Array.from({ length: 1000 }, (_, i) => ((i + 0.5) / 1000 - 0.5) * TALK_BREAK_IN.jitter);
const chance = (s: BreakInSheet): number => DRAWS.filter((j) => breaksIn(s, j)).length / DRAWS.length;

describe("breaking in on a private word", () => {
  it("a bold houseguest is far likelier to break in than a timid one at the same want, and a timid one barely ever does", () => {
    expect(boldnessOf(BOLD.archetype, BOLD.strategyStyle)).toBeGreaterThan(boldnessOf(TIMID.archetype, TIMID.strategyStyle) + 0.6);
    expect(chance(sheet(BOLD, PRESSING, 0.8))).toBeGreaterThan(chance(sheet(TIMID, PRESSING, 0.8)));
    expect(chance(sheet(BOLD, PRESSING))).toBeGreaterThan(chance(sheet(TIMID, PRESSING)) + 0.05);
    expect(chance(sheet(TIMID, PRESSING))).toBe(0);
    expect(chance(sheet(BOLD, PRESSING))).toBeGreaterThan(0.05);
  });
  it("a mild want rarely pushes a middling houseguest in, a pressing one more often; feeling threatened by the two pushes further", () => {
    const mid = { archetype: "mastermind", strategyStyle: "strategic" };
    expect(chance(sheet(mid, PRESSING, 1))).toBeGreaterThan(chance(sheet(mid, MILD, 1)));
    expect(chance(sheet(mid, MILD))).toBe(0);
    const close = (bondToPartner: number) => chance({ ...sheet(mid, PRESSING, 1), bondToPartner });
    expect(close(0.8)).toBeGreaterThan(close(0.1)); // a friend of the one in the talk comes in more readily
    const floater = { archetype: "floater", strategyStyle: "strategic" };
    expect(chance(sheet(floater, PRESSING, 1))).toBeGreaterThan(chance(sheet(floater, PRESSING, 0.3)));
    expect(chance(sheet(floater, MILD, 0.3))).toBe(0);
  });
  it("monotone: more urgency, boldness or threat never turns a break-in into a wait", () => {
    for (let b = 0; b <= 1; b += 0.1) for (let u = DESIRE.threshold; u < 2; u += 0.1) for (let t = 0; t <= 1; t += 0.1) for (const j of [-0.4, 0, 0.4]) {
      const s = { urgency: u, threshold: DESIRE.threshold, boldness: b, threat: t };
      if (!breaksIn(s, j)) continue;
      expect(breaksIn({ ...s, urgency: u + 0.1 }, j)).toBe(true);
      expect(breaksIn({ ...s, boldness: Math.min(1, b + 0.1) }, j)).toBe(true);
      expect(breaksIn({ ...s, threat: Math.min(1, t + 0.1) }, j)).toBe(true);
    }
  });
});

/** ORW-1535 rate call: a distribution test over a fixed sample of sheets (every archetype x style, three wants, calm and wary) and the fixed sweep of draws. Each quarter-hour chance is small; a talk has many quarter hours, which is how about 1 talk in 8 sees one. */
describe("the break-in chance by who they are (a fixed sample of sheets)", () => {
  const ARCHETYPES = ["comp-beast", "mastermind", "social-butterfly", "floater", "villain", "underdog", "flirt", "loyalist", "wildcard", "analyst", "hothead", "peacemaker"];
  const STYLES = ["aggressive", "emotional", "social", "strategic", "loyal", "under-the-radar"];
  const WANTS = [DESIRE.threshold, MILD, PRESSING];
  const THREATS = [0.2, 0.8];
  const mean = (xs: number[]): number => xs.reduce((a, b) => a + b, 0) / xs.length;
  const byArchetype = (a: string): number => mean(STYLES.flatMap((st) => WANTS.flatMap((u) => THREATS.map((t) => chance(sheet({ archetype: a, strategyStyle: st }, u, t))))));
  const overall = mean(ARCHETYPES.map(byArchetype));

  it("the quarter-hour chance sits in a small band overall (nobody is in every talk)", () => {
    expect(overall).toBeGreaterThan(0.005);
    expect(overall).toBeLessThan(0.06);
  });
  it("hotheads, villains and wildcards lead; peacemakers and loyalists are the rarest", () => {
    const rate = Object.fromEntries(ARCHETYPES.map((a) => [a, byArchetype(a)]));
    const bold = Math.min(rate.hothead!, rate.villain!, rate.wildcard!);
    const rest = ARCHETYPES.filter((a) => !["hothead", "villain", "wildcard"].includes(a));
    for (const a of rest) expect(bold, `${a} is not bolder than the three leaders`).toBeGreaterThan(rate[a]!);
    const rarest = [rate.peacemaker!, rate.loyalist!];
    for (const a of ARCHETYPES.filter((x) => !["peacemaker", "loyalist"].includes(x))) expect(Math.max(...rarest), `${a}`).toBeLessThanOrEqual(rate[a]!);
    expect(rate.hothead!).toBeGreaterThan(5 * Math.max(...rarest) + 0.001);
  });
});
