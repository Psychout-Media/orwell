import { describe, it, expect } from "vitest";
import { buildSystemPrompt } from "../../src/engine/momentPrompts";
import { GameSessionAdapter } from "../../src/adapters/engine/GameSessionAdapter";

/**
 * ORW-1197: the INVITATIONS rule (ORW-1174: only a houseguest in the room with the player can invite them, an absent one sends none)
 * was skipped for the whole premiere, which covers the bedroom night when houseguests are apart. It now rides the premiere prompt too.
 */
describe("the premiere prompt carries the INVITATIONS rule (ORW-1197)", () => {
  it("includes the INVITATIONS engine rule while view.premiere is set", () => {
    const g = new GameSessionAdapter();
    g.createCharacter({ playerName: "The Player", seed: 7 });
    const view = g.getGameState();
    expect(view.premiere).toBeTruthy();
    expect(view.whereabouts).toBeTruthy();
    const prompt = buildSystemPrompt("premiere", view);
    expect(prompt).toContain("INVITATIONS (engine rule)");
    expect(prompt).toContain("A houseguest who is not here sends none");
  });
});
