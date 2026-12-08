import { advancePremiere } from "../support/premiereAdvance";
import { describe, it, expect } from "vitest";
import { GameSessionRegistry } from "../../src/composition/registry";
import { GameSessionAdapter } from "../../src/adapters/engine/GameSessionAdapter";
import { PLAYER } from "../../src/domain/ids";
import { resolvePending } from "../../features/support/answerPending";

/**
 * ORW-1130: a whole 16-person circle driven turn by turn with a stub narrator that voices exactly the batch the board lists. The engine records only its own releases (nothing a reply says is reported to it),
 * so every houseguest gets exactly one release, nobody toasts twice, and the circle closes.
 * Roles only; the stub's lines carry no names.
 */
type Pe = { stage: string; order: string[]; spoke: string[] };
const peOf = (s: GameSessionAdapter) => (s as unknown as { live: { premiereEntrance: Pe } }).live.premiereEntrance;
type Sp = { id?: string; name: string; host?: true; isPlayer?: true };

function fullCircle(seed: number): { voicings: Record<string, number>; closed: boolean; turns: number } {
  const s = new GameSessionRegistry().sandboxFor(`fc1130-${seed}`).session as GameSessionAdapter;
  s.setPremiereEntrancesEnabled(true); s.setBedRushEnabled(true); s.setHouseTourEnabled(true); s.setMeetTheCastEnabled(true);
  s.createCharacter({ playerName: "P", seed });
  s.noteMessage({ messageId: "m1" });
  for (let i = 0; i < 40 && peOf(s).stage === "entrances"; i++) { const v = advancePremiere(s); if (v.pending) resolvePending(v.pending, (req) => void s.submitDecision(req)); }
  const voicings: Record<string, number> = {};
  let turns = 0;
  for (; turns < 60 && peOf(s).stage === "toast"; turns++) {
    advancePremiere(s);
    const e = s.premiereIntros()?.entrance;
    if (!e || e.stage !== "toast") break;
    // the stub narrator voices the batch the board lists (never the host or the player's slot)
    for (const x of (e.speakers ?? []) as Sp[]) {
      if (x.host || x.isPlayer || !x.id) continue;
      voicings[x.id] = (voicings[x.id] ?? 0) + 1;
    }
  }
  return { voicings, closed: peOf(s).stage === "done" || s.premiereIntros()?.entrance === undefined, turns };
}

describe("a whole champagne circle with a stub narrator", () => {
  for (const seed of [41, 42, 43]) {
    it(`seed ${seed}: each houseguest is released exactly once, nobody toasts twice and the circle closes`, () => {
      const r = fullCircle(seed);
      expect(Object.entries(r.voicings).filter(([, c]) => c !== 1).map(([id]) => id), "houseguests released other than once").toEqual([]);
      expect(r.closed, "the circle closed").toBe(true);
      expect(r.turns, "inside the turn budget").toBeLessThan(60);
      expect(Object.keys(r.voicings).length, "everyone but the player toasted").toBe(15);
    });
  }
});
