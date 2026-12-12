import { describe, it, expect, afterEach } from "vitest";
import { GameSessionAdapter } from "../../src/adapters/engine/GameSessionAdapter";
import { GameSessionRegistry } from "../../src/composition/registry";
import { PLAYER } from "../../src/domain/ids";
import { SeededRandom } from "../../src/adapters/random/SeededRandom";

/**
 * ORW-1243 slice 1 (the world advanced on message count: "a houseguest asks a question and is gone before the answer"): a houseguest the delivered reply names and who stands in the player's room spoke with the
 * player this turn, so the engine's next tick does not walk them out; one named from outside the room is not walked in. Only that rule: off-screen movement elsewhere is unchanged. Roles only; a replay seed set.
 */
afterEach(() => GameSessionAdapter.setTimeOfDayEnabled(null));
type Internals = { presence: Map<string, string>; presenceBase: Map<string, string> | null; presenceTick(rng: SeededRandom): void; nameOf(id: string): string };
function setup(seed: number) {
  GameSessionAdapter.setTimeOfDayEnabled(false);
  const sb = new GameSessionRegistry().sandboxFor(`spoke-${Math.random()}`);
  sb.session.createCharacter({ playerName: "The Player", archetype: "floater", seed });
  sb.session.advanceGame();
  sb.session.noteMessage({ messageId: "m1" });
  const s = sb.session as unknown as Internals;
  const npcs = sb.session.livingIds().filter((i) => i !== PLAYER);
  const put = (id: string, room: string) => { s.presence.set(id, room); s.presenceBase?.set(id, room); };
  put(PLAYER, "living-room");
  return { sb, s, npcs, put };
}
const SEEDS = Array.from({ length: 24 }, (_, i) => i + 1);
/** one tick with the player held in the living room; the room `who` is in after it */
function tickOnce(s: Internals, who: string, seed: number): string | undefined {
  s.presence.set(PLAYER, "living-room"); s.presenceBase?.set(PLAYER, "living-room");
  s.presenceTick(new SeededRandom(seed * 7919));
  return s.presence.get(who);
}

describe("ORW-1243: a houseguest who spoke with the player this turn is not moved out of or into the player's room on the next tick", () => {
  it("named in the delivered reply and in the room: still in the room after the tick, on every seed", () => {
    for (const seed of SEEDS) {
      const { sb, s, npcs, put } = setup(seed);
      const a = npcs[2]!;
      put(a, "living-room");
      sb.session.noteMessage({ messageId: "m2" });
      (sb.session as unknown as { noteReplyDelivered(r: { text: string }): unknown }).noteReplyDelivered({ text: `${s.nameOf(a)} leans in and asks the player a question.` });
      expect(tickOnce(s, a, seed), `seed ${seed}`).toBe("living-room");
    }
  });
  it("control: the same houseguest, not named by any reply, leaves on some seed (the tick can move them)", () => {
    let left = 0;
    for (const seed of SEEDS) {
      const { s, npcs, put } = setup(seed);
      const a = npcs[2]!;
      put(a, "living-room");
      let room: string | undefined = "living-room";
      for (let t = 0; t < 40 && room === "living-room"; t++) room = tickOnce(s, a, seed + t);
      if (room !== "living-room") left++;
    }
    expect(left).toBeGreaterThan(0);
  });
  it("named from an adjacent room: not walked into the player's room by the next tick, on every seed", () => {
    for (const seed of SEEDS) {
      const { sb, s, npcs, put } = setup(seed);
      const a = npcs[2]!;
      put(a, "kitchen");
      sb.session.noteMessage({ messageId: "m2" });
      (sb.session as unknown as { noteReplyDelivered(r: { text: string }): unknown }).noteReplyDelivered({ text: `${s.nameOf(a)} calls out from the kitchen.` });
      expect(tickOnce(s, a, seed), `seed ${seed}`).not.toBe("living-room");
    }
  });
  it("control: unnamed in the kitchen, the same houseguest does walk in on some seed", () => {
    let entered = 0;
    for (const seed of SEEDS) {
      const { s, npcs, put } = setup(seed);
      const a = npcs[2]!;
      put(a, "kitchen");
      if (tickOnce(s, a, seed) === "living-room") entered++;
    }
    expect(entered).toBeGreaterThan(0);
  });
  it("the hold is for the turn right after the reply only: two messages later the same named houseguest walks in on some seed", () => {
    let entered = 0;
    for (const seed of SEEDS) {
      const { sb, s, npcs, put } = setup(seed);
      const a = npcs[2]!;
      put(a, "kitchen");
      sb.session.noteMessage({ messageId: "m2" });
      (sb.session as unknown as { noteReplyDelivered(r: { text: string }): unknown }).noteReplyDelivered({ text: `${s.nameOf(a)} calls out from the kitchen.` });
      sb.session.noteMessage({ messageId: "m3" }); // the turn right after: held
      sb.session.noteMessage({ messageId: "m4" }); // the turn after that: the mark has lapsed
      put(a, "kitchen");
      if (tickOnce(s, a, seed) === "living-room") entered++;
    }
    expect(entered).toBeGreaterThan(0);
  });
});
