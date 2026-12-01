import { describe, it, expect } from "vitest";
import { GameSessionRegistry } from "../../src/composition/registry";
import { GameSessionAdapter } from "../../src/adapters/engine/GameSessionAdapter";
import { PLAYER } from "../../src/domain/ids";
import { resolvePending } from "../../features/support/answerPending";

/**
 * ORW-1130: a whole 16-person circle driven turn by turn with a stub narrator that behaves like the front end around it: it voices exactly the batch the board lists, and on some turns it also
 * runs ahead and voices houseguests the engine has not released. Every voiced toast is reported on the next release (as the web tier does). Nobody may toast twice, and the circle must close.
 * Roles only; the stub's lines carry no names.
 */
type Pe = { stage: string; order: string[]; spoke: string[] };
const peOf = (s: GameSessionAdapter) => (s as unknown as { live: { premiereEntrance: Pe } }).live.premiereEntrance;
type Sp = { id?: string; name: string; host?: true; isPlayer?: true };

function fullCircle(seed: number, overrunEvery: number): { voicings: Record<string, number>; closed: boolean; turns: number } {
  const s = new GameSessionRegistry().sandboxFor(`fc1130-${seed}-${overrunEvery}`).session as GameSessionAdapter;
  s.setPremiereEntrancesEnabled(true); s.setBedRushEnabled(true); s.setHouseTourEnabled(true); s.setMeetTheCastEnabled(true);
  s.createCharacter({ playerName: "P", seed });
  s.noteMessage({ messageId: "m1" });
  for (let i = 0; i < 40 && peOf(s).stage === "entrances"; i++) { const v = s.advanceGame(); if (v.pending) resolvePending(v.pending, (req) => void s.submitDecision(req)); }
  const nameOf = (id: string) => (s as unknown as { nameOf(i: string): string }).nameOf(id);
  const idOf = new Map(peOf(s).order.filter((x) => x !== PLAYER).map((id) => [nameOf(id), id] as const));
  const voicings: Record<string, number> = {};
  const voiced = new Set<string>(); // names the stub narrator has shown toasting, reported on every release
  let turns = 0;
  for (; turns < 60 && peOf(s).stage === "toast"; turns++) {
    s.advanceGame(voiced.size > 0 ? { toastVoiced: [...voiced] } : {});
    const e = s.premiereIntros()?.entrance;
    if (!e || e.stage !== "toast") break;
    // the stub narrator voices the batch the board lists (never the host or the player's slot)
    for (const x of (e.speakers ?? []) as Sp[]) {
      if (x.host || x.isPlayer || !x.id) continue;
      voicings[x.id] = (voicings[x.id] ?? 0) + 1;
      voiced.add(x.name);
    }
    // and now and then it runs ahead and voices two houseguests the engine has not released
    if (turns % overrunEvery === overrunEvery - 1) {
      const pe = peOf(s);
      for (const id of pe.order.filter((x) => x !== PLAYER && !pe.spoke.includes(x)).slice(0, 2)) {
        voicings[id] = (voicings[id] ?? 0) + 1;
        voiced.add(nameOf(id));
      }
    }
  }
  void idOf;
  return { voicings, closed: peOf(s).stage === "done" || s.premiereIntros()?.entrance === undefined, turns };
}

describe("a whole champagne circle with a stub narrator", () => {
  for (const [seed, every] of [[41, 100], [42, 3], [43, 2]] as const) {
    it(`seed ${seed}${every < 100 ? `, the narrator runs ahead every ${every} turns` : ", the narrator voices what it is handed"}: nobody toasts twice and the circle closes`, () => {
      const r = fullCircle(seed, every);
      const twice = Object.entries(r.voicings).filter(([, c]) => c > 1).map(([id]) => id);
      expect(twice, "houseguests who toasted more than once").toEqual([]);
      expect(r.turns, "the circle closed inside the turn budget").toBeLessThan(60);
      expect(Object.keys(r.voicings).length, "everyone but the player toasted").toBeGreaterThanOrEqual(14);
    });
  }
});
