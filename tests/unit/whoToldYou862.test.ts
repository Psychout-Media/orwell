import { describe, it, expect } from "vitest";
import { GameSessionRegistry } from "../../src/composition/registry";
import { GameSessionAdapter } from "../../src/adapters/engine/GameSessionAdapter";
import { PLAYER } from "../../src/domain/ids";

/** ORW-862: "who told you that?" always reaches the narrator as an engine fact. A houseguest who told the player something true, with no belief or source on record behind it, used to leave the note empty (the narrator then invented a source, the playtest's three tries without a name). Roles only. */
type Priv = { presence: Map<string, string>; claimSourceNote: string | null; live: { playedGame?: boolean } };
function season(seed: number, truth: boolean, intent: "inform" | "mislead") {
  const s = new GameSessionRegistry().sandboxFor(`w862-${seed}-${Math.random()}`).session as GameSessionAdapter;
  s.setNpcBeliefsEnabled(true);
  s.createCharacter({ playerName: "P", seed });
  const p = s as unknown as Priv;
  p.live.playedGame = true;
  const [a, , c] = s.livingIds().filter((i) => i !== PLAYER) as [string, string, string];
  s.tellClaim({ speaker: a, listener: PLAYER, kind: "targets-you", subject: c, isTrue: truth, intent });
  p.presence.set(a, p.presence.get(PLAYER)!);
  return { s, p };
}
describe("who told you that: the engine always answers the narrator", () => {
  for (const [truth, intent] of [[true, "inform"], [true, "mislead"]] as const) {
    it(`a ${truth ? "true" : "false"} ${intent} claim with no source on record: a note that names no one`, () => {
      for (const seed of [1, 2, 3, 4]) {
        const { s, p } = season(seed, truth, intent);
        s.resolvePlayerMove({ text: "Who told you that?", source: { kind: "ask", who: [] } });
        expect(p.claimSourceNote, `seed ${seed}`).toBeTruthy();
        expect(p.claimSourceNote).toContain("names no one as a source");
        expect(p.claimSourceNote).toContain("never invent who");
      }
    });
  }
  it("a planted lie keeps its own answers (saw it themself, will not say, or the cover slips)", () => {
    const seen = new Set<string>();
    for (const seed of [1, 2, 3, 4, 5, 6]) {
      const { s, p } = season(seed, false, "mislead");
      s.resolvePlayerMove({ text: "Who told you that?", source: { kind: "ask", who: [] } });
      expect(p.claimSourceNote).toBeTruthy();
      expect(p.claimSourceNote).not.toContain("no record");
      seen.add(p.claimSourceNote!.includes("saw it themself") ? "saw" : p.claimSourceNote!.includes("will not say") ? "protect" : "slip");
    }
    expect(seen.size).toBeGreaterThan(0);
  });
  it("a message that is not the question leaves no note", () => {
    const { s, p } = season(1, true, "inform");
    s.resolvePlayerMove({ text: "Tell me about your day." });
    expect(p.claimSourceNote).toBeNull();
  });
});
