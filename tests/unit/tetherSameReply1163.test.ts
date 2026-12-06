import { describe, it, expect, afterEach } from "vitest";
import { GameSessionAdapter } from "../../src/adapters/engine/GameSessionAdapter";
import { GameSessionRegistry } from "../../src/composition/registry";
import { PLAYER } from "../../src/domain/ids";
import { SeededRandom } from "../../src/adapters/random/SeededRandom";
import { renderGameContext } from "../../src/engine/momentPrompts";

/**
 * ORW-1159 / ORW-1160 (Ryne 2026-11-28): "Valerie asked a question, and within the next message she walked out to a different room and wasn't there to hear the answer", and "there was no transition out".
 * Rule 1: a houseguest in a live talk with the player is not walked out of the player's room by the engine's own movement; the hold lapses by itself.
 * Rule 2: every departure from the player's room since the last reply reaches the narrator as engine truth (who, where to, the engine's reason when it has one).
 * Both run through the session (GameSessionRegistry sandbox) with APIs main already has. Roles only.
 */
afterEach(() => GameSessionAdapter.setTimeOfDayEnabled(null));
type Internals = { presence: Map<string, string>; presenceBase: Map<string, string> | null; presenceTick(rng: SeededRandom): void; live: { approachAsked?: Record<string, unknown> }; absHour(): number };
function setup(seed = 11) {
  GameSessionAdapter.setTimeOfDayEnabled(false); // the clock is not the subject here: the hold is bounded by replies
  const sb = new GameSessionRegistry().sandboxFor(`tether-${Math.random()}`);
  sb.session.createCharacter({ playerName: "The Player", archetype: "floater", seed });
  sb.session.advanceGame(); // leave the premiere champagne circle
  sb.session.noteMessage({ messageId: "m1" }); // a person is playing from here
  const s = sb.session as unknown as Internals;
  const npcs = sb.session.livingIds().filter((i) => i !== PLAYER);
  s.presence.set(PLAYER, "living-room"); s.presenceBase?.set(PLAYER, "living-room");
  return { sb, s, npcs };
}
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

describe("ORW-1163: a houseguest who first speaks with the player in reply N is still in the room at the tick after reply N", () => {
  it("a scene recorded in this reply tethers its houseguest before the tick runs, on every seed", () => {
    for (const seed of SEEDS) {
      const { sb, s, npcs } = setup(seed);
      const a = npcs[2]!;
      s.presence.set(a, "living-room"); s.presenceBase?.set(a, "living-room"); // in the room, with no earlier talk, no earlier fold, no narrated move
      sb.session.noteMessage({ messageId: "m2" }); // reply N's message: nothing names them yet
      sb.commands.recordInteraction({ initiator: PLAYER, witnessSet: [PLAYER, a], content: "the first words they have with the player", kind: "bonding" });
      expect(staysThrough(s, a, 1, seed), `seed ${seed}: the tick after reply N`).toBe(true);
    }
  });
  it("control: with no scene recorded the same houseguest does leave on some seed, so the tick can move them", () => {
    let left = 0;
    for (const seed of SEEDS) {
      const { s, npcs } = setup(seed);
      const a = npcs[2]!;
      s.presence.set(a, "living-room"); s.presenceBase?.set(a, "living-room");
      if (!staysThrough(s, a, 40, seed)) left++;
    }
    expect(left).toBeGreaterThan(0);
  });
});
