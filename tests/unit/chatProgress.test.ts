import { describe, it, expect } from "vitest";
import { CHAT_SIDE_LIVE_KEYS, loopFingerprint, loopMoved } from "../../src/composition/chatProgress";

/** ORW-323: chat-side bookkeeping must not read as the live loop moving (that earned an un-debounced off-screen tick on ~35 of ~36 chat commits a game day). */
const base = { phase: "hoh-comp", week: 2, pending: null, nightDepth: 6, timeOfDay: "afternoon", desireApproachedAt: { "npc:3": 40 }, interruption: undefined as unknown };

describe("ORW-323 - loopFingerprint", () => {
  it("in message mode the clock and the A8 desire-clock bookkeeping do not change the fingerprint", () => {
    const after = { ...base, nightDepth: 7, timeOfDay: "evening", desireApproachedAt: { "npc:3": 40, "npc:9": 41 }, interruption: { npc: "npc:9", desire: "talk", atHour: 41 } };
    expect(loopFingerprint(after, true)).toBe(loopFingerprint(base, true));
  });

  it("a real loop change still moves it (a new pending, a phase, a competition)", () => {
    expect(loopFingerprint({ ...base, pending: { kind: "comp-round" } }, true)).not.toBe(loopFingerprint(base, true));
    expect(loopFingerprint({ ...base, phase: "nominations" }, true)).not.toBe(loopFingerprint(base, true));
    expect(loopFingerprint({ ...base, competition: { round: 2 } }, true)).not.toBe(loopFingerprint(base, true));
  });

  it("outside message mode nothing is stripped (the seeded calibration spine compares the whole live state, byte-identical to before)", () => {
    expect(loopFingerprint({ ...base, nightDepth: 7 }, false)).not.toBe(loopFingerprint(base, false));
    expect(loopFingerprint({ ...base, interruption: { npc: "npc:9" } }, false)).not.toBe(loopFingerprint(base, false));
    expect(loopFingerprint(base, false)).toBe(JSON.stringify(base));
    expect(loopFingerprint(undefined, true)).toBe("null");
  });

  it("the stripped keys are exactly the chat-side ones (a new key is a deliberate edit, with its own reason)", () => {
    expect([...CHAT_SIDE_LIVE_KEYS]).toEqual(["nightDepth", "timeOfDay", "interruption", "approachHeld", "desireApproachedAt", "approachAsked", "approachStreak", "approachDay", "goalApproaches", "pitched", "nightTurns", "napHoursToday", "napWake", "lifeHour", "routines", "routineSightings", "npcRoutineSightings", "playerHaunts", "talkHold", "talkAsk", "compSilentOut", "compSilentSeen", "compSilentCrown", "scenesShown", "phraseEchoed", "phraseEchoNext", "echoChains", "echoReveal", "echoLies"]); // ORW-1664: echoChains, echoReveal and echoLies are the phrase echo's who-told-you bookkeeping, written by the pick and the "who told you that?" read alone, like phraseEchoed // ORW-960: the houseguests' own routine sightings are written by house life alone, like the player's // ORW-709: approachAsked (which question each houseguest has asked, answered or awaiting) is written by the approach path alone, like desireApproachedAt // ORW-651: the routines and the player's sightings of them are written by house life alone (engine-only side state), like the others // ORW-581: lifeHour is written by house life alone (which stretch of the game hour it is on) // 0148: a nap moves the clock and the nap credit, never the loop (the orchestrator lives the slept hours via consumeNapHours) // ORW-393: nightTurns is bumped on every night message // ORW-341: the pitch ledger is written by house life alone // ORW-340: a goal-driven approach is raised by the clock alone, so it is side-state like the others // ORW-443: approachHeld is a per-turn narration flag written by the chat tick (the cap withheld an approach), never a game decision
  });

  it("ORW-393: a plain night message (nightTurns bumped alongside the clock) does not change the fingerprint", () => {
    const night = { ...base, nightDepth: 21, timeOfDay: "night", nightTurns: 3 };
    const after = { ...night, nightDepth: 21.08, nightTurns: 4 };
    expect(loopFingerprint(after, true)).toBe(loopFingerprint(night, true));
    expect(loopFingerprint(after, false)).not.toBe(loopFingerprint(night, false)); // outside message mode nothing is stripped
  });
});

describe("ORW-1464 - loopMoved agrees with comparing loopFingerprint, on every kind of change", () => {
  const base = { phase: "hoh", pending: null, nightDepth: 3, interruption: null, agendas: { a: [1, 2, { x: "y" }] }, beliefs: { b: [] }, n: 0 } as Record<string, unknown>;
  const clone = () => JSON.parse(JSON.stringify(base)) as Record<string, unknown>;
  const cases: Array<[string, (o: Record<string, unknown>) => void]> = [
    ["no change", () => {}],
    ["a chat-side key only", (o) => { o.nightDepth = 9; o.interruption = { npc: "npc:1" }; }],
    ["a chat-side key removed", (o) => { delete o.nightDepth; }],
    ["a loop key", (o) => { o.phase = "nominations"; }],
    ["a nested loop value", (o) => { (o.agendas as { a: unknown[] }).a[2] = { x: "z" }; }],
    ["an array grows", (o) => { (o.agendas as { a: unknown[] }).a.push(3); }],
    ["a key added", (o) => { o.extra = 1; }],
    ["a key removed", (o) => { delete o.n; }],
    ["key order differs", (o) => { const { phase, ...rest } = o; for (const k of Object.keys(o)) delete o[k]; Object.assign(o, rest, { phase }); }],
    ["null vs object value", (o) => { o.pending = { kind: "comp-round" }; }],
    ["array vs object", (o) => { o.beliefs = { b: {} }; }],
  ];
  for (const mode of [true, false]) for (const [name, mut] of cases) {
    it(`${name} (message mode ${mode})`, () => {
      const b = clone(), c = clone();
      mut(c);
      expect(loopMoved(b, c, mode)).toBe(loopFingerprint(b, mode) !== loopFingerprint(c, mode));
    });
  }
  it("a missing side reads as moved unless both are missing", () => {
    expect(loopMoved(null, null, true)).toBe(false);
    expect(loopMoved(undefined, null, false)).toBe(false);
    expect(loopMoved(null, clone(), true)).toBe(true);
  });
});
