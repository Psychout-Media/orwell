import { describe, it, expect } from "vitest";
import { GameSessionRegistry } from "../../src/composition/registry";
import type { GameSessionAdapter } from "../../src/adapters/engine/GameSessionAdapter";

/** The board the player-facing readers fetch lists only houseguests who have walked in during the staged premiere entrances (roles only). */
let n = 0;
function start(seed: number) {
  const sb = new GameSessionRegistry().sandboxFor(`pb${n++}`);
  sb.session.setPremiereEntrancesEnabled(true);
  sb.session.createCharacter({ playerName: "The Player", seed });
  return sb.session as GameSessionAdapter;
}
const pe = (s: GameSessionAdapter) => (s as unknown as { live: { premiereEntrance: { stage: string; arrived: number; playerPos: number; order: string[] } } }).live.premiereEntrance;

describe("premiere entrances: the board lists only who has arrived", () => {
  for (const seed of [11, 7, 3]) {
    it(`seed ${seed}: present, counts.room and counts.house follow the arrivals one at a time`, () => {
      const s = start(seed);
      let prevPresent = -1;
      for (let i = 0; i < 40 && pe(s).stage === "entrances"; i++) {
        const e = pe(s);
        const w = s.whereabouts()!;
        const inside = e.arrived > e.playerPos;
        const arrivedOthers = e.order.slice(0, e.arrived).filter((id) => id !== s.snapshot().house!.player.id).length;
        expect(w.present.length, `arrived ${e.arrived}`).toBe(arrivedOthers);
        if (prevPresent >= 0) expect(w.present.length - prevPresent).toBeLessThanOrEqual(1);
        prevPresent = w.present.length;
        if (inside) {
          expect(w.counts!.room).toBe(arrivedOthers + 1);
          expect(w.counts!.house, "the house count is who is inside, not the whole cast").toBe(e.arrived);
        } else expect(w.counts).toBeUndefined();
        s.advanceGame();
      }
      // once everyone has arrived the board is the whole house again
      const w = s.whereabouts()!;
      expect(w.present.length).toBe(15);
      expect(w.counts!.house).toBe(16);
    });
  }
});
