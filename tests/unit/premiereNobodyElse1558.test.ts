import { describe, it, expect } from "vitest";
import { GameSessionAdapter } from "../../src/adapters/engine/GameSessionAdapter";
import { renderGameContext } from "../../src/engine/momentPrompts";
import type { GameStateView } from "../../src/ports/GameSession";

/** ORW-1558: on a premiere turn with nobody due, the frame states who is inside and that nobody else exists until the game hands over an arrival. Roles only. */
const RULE = "Never make up a person: when the game hands you no new arrival";

function board(entrance: Record<string, unknown>): GameStateView {
  const s = new GameSessionAdapter();
  s.createCharacter({ playerName: "P", seed: 5 });
  const v = s.getGameState();
  return { ...v, premiere: { ...v.premiere!, entrance: { stage: "entrances", index: 0, total: 16, playerPosition: 1, playerInside: true, arrivedNames: [], ...entrance } } } as unknown as GameStateView;
}

describe("premiere frame - nobody else is in the house (ORW-1558)", () => {
  it("with nobody arrived, before and during the self-guided tour", () => {
    expect(renderGameContext(board({}))).toContain(RULE);
    const tour = renderGameContext(board({ tour: { open: true, everyoneIn: false } }));
    expect(tour).toContain(RULE);
    expect(tour).toContain("HOUSEGUESTS INSIDE BESIDES THE PLAYER: nobody yet.");
  });

  it("names the houseguests who are inside", () => {
    const tour = renderGameContext(board({ index: 2, arrivedNames: ["Inside One"], tour: { open: true, everyoneIn: false } }));
    expect(tour).toContain("HOUSEGUESTS INSIDE BESIDES THE PLAYER: Inside One.");
  });

  it("stops once everyone is in", () => {
    expect(renderGameContext(board({ index: 16, tour: { open: true, everyoneIn: true } }))).not.toContain(RULE);
  });
});
