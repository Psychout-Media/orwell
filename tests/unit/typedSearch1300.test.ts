import { describe, it, expect } from "vitest";
import { GameSessionAdapter } from "../../src/adapters/engine/GameSessionAdapter";

// ORW-1300 (TC-3.12 slice 1): the reading's typed search target (a houseguest id) is the search: the engine reads no search from the words.

function started(seed: number): GameSessionAdapter {
  const s = new GameSessionAdapter();
  s.createCharacter({ playerName: "The Player", seed });
  ((s as unknown as { live: { champagneCircle?: string } }).live).champagneCircle = undefined;
  s.movePlayer("backyard");
  return s;
}
const npcIds = (s: GameSessionAdapter): string[] => (s as unknown as { house: { npcs: { id: string }[] } }).house.npcs.map((n) => n.id);

describe("ORW-1300 typed search", () => {
  it("a typed search walks to a living houseguest whatever the words say", () => {
    const s = started(41);
    const id = npcIds(s)[0]!;
    const r = s.resolvePlayerMove({ text: "hmm", search: { who: id }, skip: ["move", "bed"], decidedBy: "reading", maxLegs: 6 });
    expect(r.search?.target?.id).toBe(id);
  });
  it("an unknown id searches for nothing", () => {
    const s = started(42);
    const r = s.resolvePlayerMove({ text: "hmm", search: { who: "npc:999" }, skip: ["move", "bed"], decidedBy: "reading" });
    expect(r.search).toBeUndefined();
  });
});
