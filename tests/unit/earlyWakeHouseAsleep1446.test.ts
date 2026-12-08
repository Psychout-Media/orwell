import { describe, it, expect } from "vitest";
import { GameSessionRegistry } from "../../src/composition/registry";
import type { GameSessionAdapter } from "../../src/adapters/engine/GameSessionAdapter";

/**
 * ORW-1446 (bed-wake-probe N5 failed every night: on night 1, a player who wakes at 5:00am on Day 2 finds all 15 houseguests awake). The player owns their bedtime (ADR 0006), so a goodnight goes through with the
 * premiere toast still open, and the circle stays open (ORW-1134: no leftover bed). Since #3583 (ORW-1156) a whole-house event in session publishes the whole house as awake, so the player woke before the
 * house's call to a full house. The hold now stands down in the pre-dawn window after the player's own bed (the house's own sleep stands); in the evening, with the player up, it still holds the house up
 * (#3583's case). Constructed state: the circle is put in the engine's own `gathered` state at bedtime; the played version is the nightly probe itself. Roles only.
 */
type Live = { champagneCircle?: string; nightDepth?: number };
type View = { awake?: unknown[]; asleep?: unknown[]; phase?: string; timeOfDay?: string };
/** The probe's own night 1: a played game that only talks (noteMessage) until the evening, with the circle open. */
function evening() {
  const s = new GameSessionRegistry().sandboxFor("c1446").session as GameSessionAdapter;
  s.createCharacter({ playerName: "The Player", seed: 3 });
  let n = 0;
  while ((s.getGameState() as View).timeOfDay !== "night" && n < 600) s.noteMessage({ messageId: `m${n++}` });
  expect((s.getGameState() as View).timeOfDay, "it is evening").toBe("night");
  expect((s.getGameState() as View).phase, "still the premiere, as in the probe's night 1").toBe("premiere");
  const live = (s as unknown as { live: Live }).live;
  live.champagneCircle = "gathered";
  return { s, live };
}

describe("ORW-1446: a circle left open at bedtime does not wake the whole house for an early riser", () => {
  it("evening, the player up, the circle open: the house is held up (#3583, unchanged)", () => {
    const { s } = evening();
    expect((s.getGameState() as View).awake?.length ?? 0, "control: the circle holds the house up while the player is up").toBeGreaterThan(0);
  });
  it("a goodnight with the circle open: the player wakes in the small hours, the circle is still open (ORW-1134), and the house is asleep", () => {
    const { s, live } = evening();
    const r = s.turnIn();
    expect(r.held, "the goodnight went through").toBeUndefined();
    expect(live.nightDepth! % 24, "an early wake, before 6am (the probe's N5 window)").toBeLessThan(6);
    expect(live.champagneCircle, "the circle is still open: no leftover bed (ORW-1134)").toBe("gathered");
    expect((s.getGameState() as View).awake ?? [], "nobody is up before 6am").toHaveLength(0);
  });
});
