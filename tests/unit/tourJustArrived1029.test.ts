import { describe, it, expect } from "vitest";
import { GameSessionAdapter } from "../../src/adapters/engine/GameSessionAdapter";
import { renderGameContext } from "../../src/engine/momentPrompts";
import type { GameStateView } from "../../src/ports/GameSession";

/** ORW-1029 - once the player is inside (self-guided tour), a committed-but-unvoiced arrival is still handed to the narrator. Roles only. */
function board(): GameStateView {
  const s = new GameSessionAdapter();
  s.createCharacter({ playerName: "P", seed: 5 });
  return s.getGameState();
}
const withEntrance = (v: GameStateView, entrance: unknown): GameStateView =>
  ({ ...v, premiere: { ...v.premiere!, entrance } }) as unknown as GameStateView;

describe("premiere tour branch - just arrived", () => {
  const v = board();
  const guest = v.premiere!.met[0]!.houseguest;
  const tour = (extra: object) => withEntrance(v, {
    stage: "entrances", index: 14, total: 16, playerPosition: 9, arrivedNames: ["Inside One"],
    tour: { open: true, everyoneIn: false }, ...extra,
  });
  it("names the unvoiced arrival with the one-arrival vignette instruction", () => {
    const ctx = renderGameContext(tour({ justArrived: { id: guest.id, name: guest.name } }));
    expect(ctx).toContain("THE SELF-GUIDED TOUR");
    expect(ctx).toContain(`JUST ARRIVED: ${guest.name}`);
    expect(ctx).toContain("Voice this ONE arrival");
  });
  it("says nothing new when the arrival was already voiced, or when nobody just arrived", () => {
    expect(renderGameContext(tour({ justArrived: { id: guest.id, name: guest.name }, voiced: true }))).not.toContain("JUST ARRIVED");
    expect(renderGameContext(tour({}))).not.toContain("JUST ARRIVED");
  });
});
