import { describe, it, expect } from "vitest";
import { GameSessionRegistry } from "../../src/composition/registry";

/** ORW-751 (0208 rule 1): the game-state view carries the player's own previous characters (name and season number) only once a season has ended, and nothing else of theirs. Roles only. */
describe("ownCharacters on the game-state view", () => {
  it("absent during a season", () => {
    const s = new GameSessionRegistry().sandboxFor("own751-a").session as any;
    s.createCharacter({ playerName: "P", seed: 3 });
    expect(s.getGameState().ownCharacters).toBeUndefined();
  });
  it("carries name and season only after the season ends", () => {
    const s = new GameSessionRegistry().sandboxFor("own751-b").session as any;
    s.createCharacter({ playerName: "P", seed: 3 });
    s.live.playedGame = true;
    s.live.finished = true;
    s.setOwnCharacterSource(() => ({ past: [{ season: 1, name: "Earlier", fields: { playerName: "Earlier", backstory: "x" } }], current: 2 }));
    const v = s.getGameState();
    expect(v.ownCharacters).toEqual([{ season: 1, name: "Earlier" }, { season: 2, name: "P" }]);
    expect(JSON.stringify(v.ownCharacters)).not.toContain("backstory");
  });
});
