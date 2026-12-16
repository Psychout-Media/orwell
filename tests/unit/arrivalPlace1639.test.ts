import { describe, it, expect } from "vitest";
import { GameSessionRegistry } from "../../src/composition/registry";
import type { GameSessionAdapter } from "../../src/adapters/engine/GameSessionAdapter";

/** ORW-1639: while the houseguests walk in one by one, the engine reports how many come in before the player (`entrance.beforeYou`; 0 = the player is next), never rising, and it is gone once the player is inside. A count only: no names. Roles only. */
let n = 0;
function start(seed: number) {
  const sb = new GameSessionRegistry().sandboxFor(`ap${n++}`);
  sb.session.setPremiereEntrancesEnabled(true);
  sb.session.createCharacter({ playerName: "The Player", seed });
  return sb.session as GameSessionAdapter;
}
const live = (s: GameSessionAdapter) => s.snapshot().live!.premiereEntrance!;

describe("ORW-1639 the player's place in the arrival queue", () => {
  it("is the engine's own order minus those already in, never rises, and is gone once the player is inside", () => {
    for (const seed of [3, 11, 21]) {
      const s = start(seed);
      const seen: number[] = [];
      let sawInside = false;
      for (let i = 0; i < 40 && s.premiereIntros()?.entrance?.stage === "entrances"; i++) {
        const e = s.premiereIntros()!.entrance!;
        const pe = live(s);
        if (e.playerInside) { sawInside = true; expect(e.beforeYou, "inside: no cue").toBeUndefined(); }
        else { expect(e.beforeYou).toBe(pe.playerPos - pe.arrived); seen.push(e.beforeYou!); }
        s.advanceGame();
      }
      expect(seen.length, "the cue shows before the player walks in").toBeGreaterThan(0);
      for (let i = 1; i < seen.length; i++) expect(seen[i]).toBeLessThanOrEqual(seen[i - 1]!);
      expect(seen[seen.length - 1], "the last cue before the player's own entrance says they are next").toBe(0);
      expect(sawInside).toBe(true);
      expect(s.premiereIntros()?.entrance?.beforeYou, "after the entrances: no cue").toBeUndefined();
    }
  }, 120_000);
});
