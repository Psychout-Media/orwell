import { describe, it, expect, afterEach } from "vitest";
import { GameSessionRegistry } from "../../src/composition/registry";
import { GameSessionAdapter } from "../../src/adapters/engine/GameSessionAdapter";
import { PLAYER } from "../../src/domain/ids";
import { SeededRandom } from "../../src/adapters/random/SeededRandom";
import { DESIRE } from "../../src/engine/desireClock";

/**
 * ORW-1006 (Ryne 2026-12-03, the turn contract, ORW-1245: "discourages NPCs from leaving randomly during conversations. Sometimes it appears that they just disappear"; the same family as
 * ORW-1159/ORW-1426). A houseguest steps up to the player with a hostile approach and the player sees them arrive. The player answers kindly in their next message, but the engine's own
 * movement had taken the houseguest to another room, so the answer names someone the engine places elsewhere: a phantom witness (BL-014, correctly refused), the record never closes as
 * answered, and the fight folds days later. The fix is the other half: an approacher whose step has surfaced (a `shown` record) is held in the player's room through the answer hold, like
 * a houseguest who asked a question and was not answered (ORW-1159). The phantom-witness rule is untouched. Constructed state; roles only.
 */
afterEach(() => GameSessionAdapter.setTimeOfDayEnabled(null));
type Rec = { actor: string; status: string };
type Internals = {
  presence: Map<string, string>; presenceBase: Map<string, string> | null; presenceTick(rng: SeededRandom): void; absHour(): number;
  noteAimedStep(p: object, hostile: boolean, day: number): void;
  live: { dayNumber?: number; week: number; aimedAtPlayer?: Array<Rec & { hour: number }> };
};
function setup(seed: number) {
  GameSessionAdapter.setTimeOfDayEnabled(false); // the clock is not the subject: the hold is bounded by the answer hold
  const sb = new GameSessionRegistry().sandboxFor(`aimed1006-${Math.random()}`);
  sb.session.createCharacter({ playerName: "The Player", archetype: "floater", seed });
  sb.session.advanceGame(); // leave the premiere champagne circle
  sb.session.noteMessage({ messageId: "m1" }); // a person is playing from here
  const s = sb.session as unknown as Internals;
  const actor = sb.session.livingIds().filter((i) => i !== PLAYER)[0]!;
  s.presence.set(PLAYER, "living-room"); s.presenceBase?.set(PLAYER, "living-room");
  s.presence.set(actor, "living-room"); s.presenceBase?.set(actor, "living-room");
  return { sb, s, actor };
}
const stage = (s: Internals, actor: string, status: "shown" | "answered") => {
  s.noteAimedStep({ actor, goalId: `${actor}:week:get-them-out:d1`, goalKind: "get-them-out", kind: "confront", with: [PLAYER] }, true, s.live.dayNumber ?? s.live.week);
  const r = s.live.aimedAtPlayer!.find((x) => x.actor === actor)!;
  r.status = status;
  return r;
};
/** Tick the house `n` times with the player held in the living room; true while `who` never leaves it. */
function staysThrough(s: Internals, who: string, n: number, seed: number): boolean {
  const rng = new SeededRandom(seed * 7919);
  for (let t = 0; t < n; t++) {
    s.presence.set(PLAYER, "living-room"); s.presenceBase?.set(PLAYER, "living-room");
    s.presenceTick(rng);
    if (s.presence.get(who) !== "living-room") return false;
  }
  return true;
}
const SEEDS = [1, 2, 3, 4, 5, 6];

describe("ORW-1006: a houseguest whose hostile approach surfaced is held in the player's room until it is answered or lapses", () => {
  it("control: with no record at all, the houseguest does leave on some seed (the house really moves)", () => {
    let left = 0;
    for (const seed of SEEDS) { const { s, actor } = setup(seed); if (!staysThrough(s, actor, 60, seed)) left++; }
    expect(left).toBeGreaterThan(0);
  });
  it("a shown hostile approach holds the approacher in the room, on every seed", () => {
    for (const seed of SEEDS) {
      const { s, actor } = setup(seed);
      stage(s, actor, "shown");
      expect(staysThrough(s, actor, 60, seed), `seed ${seed}`).toBe(true);
    }
  });
  it("an answered record holds no one: the hold is only for an approach still waiting for its answer", () => {
    let left = 0;
    for (const seed of SEEDS) { const { s, actor } = setup(seed); stage(s, actor, "answered"); if (!staysThrough(s, actor, 60, seed)) left++; }
    expect(left).toBeGreaterThan(0);
  });
  it("the hold is bounded: past the approach cooldown the record no longer holds", () => {
    let left = 0;
    for (const seed of SEEDS) {
      const { s, actor } = setup(seed);
      const r = stage(s, actor, "shown");
      r.hour = s.absHour() - DESIRE.cooldownHours - 1;
      if (!staysThrough(s, actor, 60, seed)) left++;
    }
    expect(left).toBeGreaterThan(0);
  });

  it("ORW-1006 acceptance: a kind answer in the same room, inside the window, closes the shown hostile approach as answered, never ignored", () => {
    for (const seed of SEEDS) {
      const { sb, s, actor } = setup(seed);
      const r = stage(s, actor, "shown");
      // the approacher is still in the player's room (held), so the answer's witness set names someone the engine places there
      expect(staysThrough(s, actor, 12, seed), `seed ${seed}`).toBe(true);
      s.presence.set(PLAYER, "living-room"); s.presenceBase?.set(PLAYER, "living-room");
      sb.session.noteMessage({ messageId: "m2" }); // the answer is a new message: the engine's send-time roster is taken now, with the held approacher in the room
      const res = sb.commands.recordInteraction({ initiator: PLAYER, witnessSet: [PLAYER, actor], content: "answered the approach kindly", kind: "bonding" });
      expect(res.eventId, `seed ${seed}: the answer must be recorded, not refused as a phantom witness`).toBeTruthy();
      expect(r.status, `seed ${seed}`).toBe("answered");
    }
  });
});
