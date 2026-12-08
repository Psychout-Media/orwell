import { describe, it, expect } from "vitest";
import { GameSessionAdapter } from "../../src/adapters/engine/GameSessionAdapter";
import { physicalFacetToAppearance } from "../../src/engine/portraitPrompts";

/**
 * ORW-673 (L29 closed on the authoring paths): a card carries ONE source for the look. The seeded floor derived the prose `appearance` from the structured facet, but the
 * two write-backs that change the look afterwards (the profile authoring that replaces the facet, and the genesis writer's own `appearance` line) left the old prose in place
 * or took the writer's line, so the prose and the facet disagreed on 8 of 15 cards. After either write the stored prose is the facet's own description. Roles only.
 */
type Snap = { house?: { npcs: ReadonlyArray<{ id: string; character: { appearance?: string; physicalCharacteristics?: Record<string, unknown> } }> } };
const stored = (s: GameSessionAdapter, id: string) => (s.snapshot() as unknown as Snap).house!.npcs.find((n) => n.id === id)!.character;
const start = (): { s: GameSessionAdapter; id: string } => {
  const s = new GameSessionAdapter();
  s.createCharacter({ playerName: "The Player", seed: 21 });
  return { s, id: s.getGameState().house[0]!.id };
};

describe("the prose appearance follows the structured look after an authoring write", () => {
  it("recordCastProfile replacing the facet re-derives the prose from it", () => {
    const { s, id } = start();
    const before = stored(s, id).appearance;
    const facet = { ...stored(s, id).physicalCharacteristics!, hair: "a close-cropped silver cut", heightBuild: "tall and wiry" };
    const res = s.recordCastProfile({ houseguestId: id, physicalCharacteristics: facet as never });
    expect(res.accepted).toBe(true);
    const c = stored(s, id);
    expect(c.appearance).toBe(physicalFacetToAppearance(c.physicalCharacteristics as never));
    expect(c.appearance).not.toBe(before); // the old prose did not survive the new look
  });
});
