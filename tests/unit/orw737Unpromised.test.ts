import { describe, it, expect } from "vitest";
import { playMixGame } from "../support/houseMixDriver";
import { PLAYER } from "../../src/domain/ids";
import type { GameStateView } from "../../src/ports/GameSession";

/**
 * ORW-737: the view says which deciders have made the player no promise about a decision still ahead of them; a promise the engine holds takes them off it. Real seeded played games. Roles only.
 */
type Sess = {
  live?: { week: number; hoh?: string; nominees?: string[]; finalNominees?: string[]; beat: string };
  ceremony: { vetoHolder?: string };
  getGameState(): GameStateView;
  declaredStanceFor(id: string): string | undefined;
  recordPromiseTerm(req: { by: string; to: string; what: string }): { accepted: boolean };
};

describe("ORW-737 who has made the player no promise", () => {
  it("names the deciders whether or not they are in the room, and a recorded promise removes them", async () => {
    let nomination = 0, veto = 0, wrong = 0, removed = 0, stillListed = 0, outside = 0;
    for (const seed of [3, 11, 5, 7]) {
      const done = new Set<string>();
      await playMixGame(seed, 700, { advanceEvery: 6, stopAtWeek: 6, onStep: (x) => {
        const s = x as Sess;
        const view = s.getGameState();
        if (!view.unpromised) return;
        const block = (s.live!.finalNominees ?? s.live!.nominees) ?? [];
        const nameOf = (s as unknown as { nameOf(id: string): string }).nameOf.bind(s);
        const byName = new Map([s.live!.hoh, s.ceremony.vetoHolder].filter((i): i is string => !!i).map((i) => [nameOf(i), i]));
        const here = new Set((view.whereabouts?.present ?? []).map((p) => p.id as string));
        for (const u of view.unpromised) {
          const id = byName.get(u.name);
          if (id && !here.has(id)) outside++;
          const decider = !!id && id !== PLAYER && (id === s.live!.hoh || (u.about === "veto" && id === s.ceremony.vetoHolder));
          if (!decider || (u.about === "nomination") !== (block.length === 0) || (u.about === "veto" && !block.includes(PLAYER))) wrong++;
          u.about === "nomination" ? nomination++ : veto++;
          const key = `${s.live!.week}:${u.about}`;
          if (!id || done.has(key)) continue;
          done.add(key);
          // the engine records a promise from that houseguest: they are no longer on the list
          if (!s.recordPromiseTerm({ by: id, to: PLAYER, what: u.about === "nomination" ? "no-nominate" : "use-veto-on" }).accepted) continue;
          removed++;
          if ((s.getGameState().unpromised ?? []).some((v) => v.name === u.name)) stillListed++;
        }
      } });
      if (nomination > 0 && veto > 0 && removed > 1) break;
    }
    expect(wrong).toBe(0);
    expect(nomination).toBeGreaterThan(0);
    expect(outside).toBeGreaterThan(0); // a decider outside the room is on the list too
    expect(removed).toBeGreaterThan(0);
    expect(stillListed).toBe(0);
    console.log({ nomination, veto, removed, outside });
  }, 240000);
});
