/** ORW-1244: duplicate and dead narrator rules were cut; each cut rule is still stated once. */
import { describe, expect, it } from "vitest";
import { BASE_GAME_MASTER_PROMPT as base, buildSystemPrompt } from "../../src/engine/momentPrompts.js";
import type { GameStateView } from "../../src/ports/GameSession.js";

const count = (s: string, needle: string) => s.split(needle).length - 1;
const view = (started: boolean) => ({ started, week: 1, phase: "social", house: [] }) as unknown as GameStateView;

describe("ORW-1244 rule cuts", () => {
  it("states the question hard stop once", () => {
    expect(base).toContain("A DIRECT QUESTION TO THE PLAYER IS A HARD STOP");
    expect(base).not.toContain("GUARD (question discipline)");
  });

  it("keeps the no-invented-mechanic rule and says the colour licence once", () => {
    expect(base).toContain("Never invent a mechanic or beat the game has not handed you");
    expect(count(base, "mall color is yours to invent")).toBe(1);
    expect(base).toContain("VOICE THE GIVEN `mood`");
  });

  it("keeps the walk-out confirmation, with the stakes spelled out once", () => {
    expect(base).toContain("only for a clear out-of-character wish to leave (see WALKING OUT above)");
    expect(base).toContain("NEVER submitDecision a confirmed self-evict");
    expect(count(base, "it cannot be undone")).toBe(1);
  });

  it("offers the casting levers only before the season starts", () => {
    expect(buildSystemPrompt("casting", view(false))).toContain("• updateCasting");
    const playing = buildSystemPrompt("social", view(true));
    expect(playing).not.toContain("• updateCasting");
    expect(playing).not.toContain("• createCharacter");
    expect(playing).toContain("• getGameState");
  });
});
