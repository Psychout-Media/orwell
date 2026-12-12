import { describe, it, expect, afterEach } from "vitest";
import { GameSessionAdapter } from "../../src/adapters/engine/GameSessionAdapter";
import { GameSessionRegistry } from "../../src/composition/registry";
import { PLAYER } from "../../src/domain/ids";
import { SeededRandom } from "../../src/adapters/random/SeededRandom";

/**
 * ORW-1243 slice 2 (TC-2.3: off-screen moves are batched to scene breaks): between two scene breaks (a change of day, part of the day, the player's room, the week, a house event, the kind of decision the game
 * waits on) a houseguest outside the player's room before and after the tick keeps their seat; the tick that finds a new break lets the moves through. Moves into or out of the player's room are not held by this
 * rule. Roles only; a replay seed set.
 */
afterEach(() => GameSessionAdapter.setTimeOfDayEnabled(null));
type Internals = { presence: Map<string, string>; presenceBase: Map<string, string> | null; presenceTick(rng: SeededRandom): void; live: { timeOfDay?: string } };
function setup(seed: number) {
  GameSessionAdapter.setTimeOfDayEnabled(false);
  const sb = new GameSessionRegistry().sandboxFor(`breaks-${Math.random()}`);
  sb.session.createCharacter({ playerName: "The Player", archetype: "floater", seed });
  sb.session.advanceGame();
  sb.session.noteMessage({ messageId: "m1" });
  const s = sb.session as unknown as Internals;
  s.presence.set(PLAYER, "living-room"); s.presenceBase?.set(PLAYER, "living-room");
  return { sb, s };
}
const SEEDS = Array.from({ length: 12 }, (_, i) => i + 1);
/** off-screen moves in one tick: a houseguest outside the player's room before and after, in a different room */
function tickAndCountOffScreen(s: Internals, seed: number, t: number): number {
  s.presence.set(PLAYER, "living-room"); s.presenceBase?.set(PLAYER, "living-room");
  const before = new Map(s.presence);
  s.presenceTick(new SeededRandom(seed * 7919 + t));
  let n = 0;
  for (const [id, room] of s.presence) { const from = before.get(id); if (id !== PLAYER && from && from !== "living-room" && room !== "living-room" && from !== room) n++; }
  return n;
}

describe("ORW-1243 slice 2: off-screen movement waits for a scene break", () => {
  it("after the first tick (which finds the break), the next 6 ticks in the same scene move nobody outside the player's room, on every seed", () => {
    for (const seed of SEEDS) {
      const { s } = setup(seed);
      tickAndCountOffScreen(s, seed, 0);
      let moved = 0;
      for (let t = 1; t <= 6; t++) moved += tickAndCountOffScreen(s, seed, t);
      expect(moved, `seed ${seed}`).toBe(0);
    }
  });
  it("control: the tick that finds a new scene break (the part of the day changed) does let off-screen moves through, on some seed", () => {
    let moved = 0;
    for (const seed of SEEDS) {
      const { s } = setup(seed);
      tickAndCountOffScreen(s, seed, 0);
      for (let t = 1; t <= 30; t++) { s.live.timeOfDay = t % 2 ? "evening" : "afternoon"; moved += tickAndCountOffScreen(s, seed, t); }
    }
    expect(moved).toBeGreaterThan(0);
  });
  it("control: a change of the player's room is a break too", () => {
    let moved = 0;
    for (const seed of SEEDS) {
      const { s } = setup(seed);
      tickAndCountOffScreen(s, seed, 0);
      for (let t = 1; t <= 30; t++) {
        const room = t % 2 ? "kitchen" : "living-room";
        s.presence.set(PLAYER, room); s.presenceBase?.set(PLAYER, room);
        const before = new Map(s.presence);
        s.presenceTick(new SeededRandom(seed * 7919 + t));
        for (const [id, r] of s.presence) { const from = before.get(id); if (id !== PLAYER && from && from !== room && r !== room && from !== r) moved++; }
      }
    }
    expect(moved).toBeGreaterThan(0);
  });
  it("control: a scene is held for six ticks only; past that the house moves again on some seed (it never goes still)", () => {
    let moved = 0;
    for (const seed of SEEDS) {
      const { s } = setup(seed);
      tickAndCountOffScreen(s, seed, 0);
      for (let t = 1; t <= 6; t++) tickAndCountOffScreen(s, seed, t);
      for (let t = 7; t <= 60; t++) moved += tickAndCountOffScreen(s, seed, t);
    }
    expect(moved).toBeGreaterThan(0);
  });
});
