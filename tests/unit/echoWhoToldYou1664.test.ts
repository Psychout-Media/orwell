import { describe, it, expect } from "vitest";
import { GameSessionRegistry } from "../../src/composition/registry";
import { GameSessionAdapter } from "../../src/adapters/engine/GameSessionAdapter";
import { PLAYER } from "../../src/domain/ids";

/**
 * ORW-1664 acceptance 4 (Coordinator ruling 12-16): a houseguest who used the player's own words back is asked "who told you that?" and answers from what THEY know (their own teller, never the original confidant they
 * may not know about). Open: names their teller. Loyal: will not say. Cunning: may name someone else, recorded as a lie. The chain walks back one step at a time. Roles only.
 */
type Priv = { presence: Map<string, string>; claimSourceNote: string | null; fakingCunningOf(id: string): number; live: { playedGame?: boolean; echoChains?: Record<string, string[]>; echoReveal?: Record<string, number>; echoLies?: Array<{ factId: string; holder: string; said: string }> } };
const FACT = "player-fact:confided:e1";
function season(seed: number) {
  const s = new GameSessionRegistry().sandboxFor(`w1664-${seed}-${Math.random()}`).session as GameSessionAdapter;
  s.createCharacter({ playerName: "P", seed });
  const p = s as unknown as Priv;
  p.live.playedGame = true;
  const [echoer, teller, confidant, bystander] = s.livingIds().filter((i) => i !== PLAYER) as [string, string, string, string];
  // the echoer heard it from the teller, who heard it from the confidant, who heard it from the player
  p.live.echoChains = { [FACT]: [echoer, teller, confidant, PLAYER] };
  p.live.echoReveal = { [FACT]: 1 };
  for (const id of [echoer, teller, confidant, bystander]) p.presence.set(id, p.presence.get(PLAYER)!);
  return { s, p, echoer, teller, confidant, bystander };
}
const nm = (s: GameSessionAdapter, id: string): string => (s as unknown as { nameOf(i: string): string }).nameOf(id);
const ask = (s: GameSessionAdapter, text = "Who told you that?", who: string[] = []) => s.resolvePlayerMove({ text, source: { kind: "ask", who } });

describe("ORW-1664 acceptance 4: who told you that, asked of someone who repeated the player's words", () => {
  it("the echoer names their OWN teller or will not say; never the original confidant", () => {
    const seen = new Set<string>();
    for (const seed of [1, 2, 3, 4, 5, 6, 7, 8]) {
      const g = season(seed);
      g.p.fakingCunningOf = () => 0; // nobody lies here
      ask(g.s);
      const note = g.p.claimSourceNote ?? "";
      expect(note, `seed ${seed}`).toBeTruthy();
      expect(note).not.toContain(nm(g.s, g.confidant));
      seen.add(note.includes("will not say") ? "protect" : note.includes(nm(g.s, g.teller)) ? "name" : "other");
    }
    expect(seen.has("other")).toBe(false);
    expect(seen.size, "open ones name, loyal ones refuse: both come up across seeds").toBe(2);
  });

  it("only the echoer can be asked at first; a true name lets the player ask that teller next, one step at a time", () => {
    for (const seed of [1, 2, 3, 4, 5, 6, 7, 8, 9, 10]) {
      const g = season(seed);
      g.p.fakingCunningOf = () => 0;
      ask(g.s, `Who told you that, ${nm(g.s, g.teller)}?`, [g.teller]); // not revealed yet: not read as an echo question
      expect(g.p.claimSourceNote ?? "", `seed ${seed}: the teller is not askable before they are named`).not.toContain(nm(g.s, g.confidant));
      expect(g.p.live.echoReveal![FACT]).toBe(1);
      ask(g.s, `Who told you that, ${nm(g.s, g.echoer)}?`, [g.echoer]);
      if (!(g.p.claimSourceNote ?? "").includes(nm(g.s, g.teller)) || (g.p.claimSourceNote ?? "").includes("will not say")) continue;
      expect(g.p.live.echoReveal![FACT], "the named teller can now be asked").toBe(2);
      ask(g.s, `Who told you that, ${nm(g.s, g.teller)}?`, [g.teller]);
      expect(g.p.live.echoReveal![FACT] >= 2).toBe(true);
      return;
    }
    throw new Error("no seed had the echoer name their teller");
  });

  it("the end of the chain is the player themself: the confidant says they heard it from the player", () => {
    const g = season(2);
    g.p.live.echoReveal = { [FACT]: 3 };
    ask(g.s, `Who told you that, ${nm(g.s, g.confidant)}?`, [g.confidant]);
    expect(g.p.claimSourceNote).toContain("heard it from the player themself");
  });

  it("a cunning houseguest may name someone else; the lie is recorded, never names anyone in the chain, and the teller is not named", () => {
    let lies = 0;
    for (const seed of [1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11, 12, 13, 14, 15, 16, 17, 18, 19, 20]) {
      const g = season(seed);
      g.p.fakingCunningOf = () => 1;
      ask(g.s);
      for (const l of g.p.live.echoLies ?? []) {
        lies++;
        expect([g.echoer, g.teller, g.confidant, PLAYER]).not.toContain(l.said);
        expect(g.p.claimSourceNote).toContain(nm(g.s, l.said));
        expect(g.p.claimSourceNote).not.toContain(nm(g.s, g.teller));
      }
    }
    expect(lies, "a cunning houseguest lies on a bounded share of asks").toBeGreaterThan(0);
  });

  it("with no echo on record, the ordinary question is untouched", () => {
    const g = season(1);
    g.p.live.echoChains = undefined;
    ask(g.s);
    expect(g.p.live.echoReveal![FACT]).toBe(1);
    expect(g.p.live.echoLies ?? []).toEqual([]);
  });
});
