import { describe, it, expect } from "vitest";
import { playerSeatLines } from "../../src/engine/momentPrompts";
import { GameSessionAdapter } from "../../src/adapters/engine/GameSessionAdapter";

/** ORW-735: the player's own seat of power is a flat engine fact next to the HOH line. Roles only. */
describe("ORW-735 - the player's HOH seat is stated, not inferred", () => {
  it("player NOT HOH: says so and names the actual HOH", () => {
    const [line] = playerSeatLines({ hoh: { id: "npc-hoh", name: "The HOH Role" } }, "player");
    expect(line).toContain("The player is NOT the HOH this week (The HOH Role is)");
    expect(line).not.toMatch(/nominat|replacement|spare|veto/i);
    expect(line).not.toContain("IS the HOH");
  });
  it("player HOH: says the nominations are theirs", () => {
    const [line] = playerSeatLines({ hoh: { id: "player", name: "P" } }, "player");
    expect(line).toContain("The player IS the HOH this week");
    expect(line).not.toMatch(/nominat|replacement/i);
    expect(line).not.toContain("NOT the HOH");
  });
  it("nothing before an HOH is crowned, or without a player id", () => {
    expect(playerSeatLines({ hoh: null }, "player")).toEqual([]);
    expect(playerSeatLines({ hoh: { id: "x", name: "N" } }, undefined)).toEqual([]);
  });
  it("the live prompt carries the line and it matches the board (and leaks nothing hidden)", () => {
    let checked = 0;
    for (const seed of [81000, 81001, 81002]) {
      const s = new GameSessionAdapter();
      s.createCharacter({ playerName: "P", archetype: "social", seed });
      for (let i = 0; i < 400 && !s.getGameState().ceremony.hoh; i++) {
        const v = s.advanceGame();
        const p = v.pending;
        if (p?.kind === "comp-intent") s.submitDecision({ kind: "comp-intent", intent: "throw" });
        else if (p?.kind === "nominations") s.submitDecision({ kind: "nominations", choice: [p.options[0]!.id, p.options[1]!.id] });
        else if (p?.options[0]) s.submitDecision({ kind: p.kind, vote: p.options[0].id, replacement: p.options[0].id } as never);
      }
      const gs = s.getGameState();
      if (!gs.ceremony.hoh) continue;
      const prompt = s.getMomentPrompt({}).systemPrompt;
      const isPlayer = gs.ceremony.hoh.id === gs.player!.id;
      expect(prompt.includes("The player IS the HOH this week")).toBe(isPlayer);
      expect(prompt.includes("The player is NOT the HOH this week")).toBe(!isPlayer);
      const line = prompt.split("\n").find((l) => /^\s+The player (IS|is NOT) the HOH this week/.test(l)) ?? "";
      expect(line).not.toMatch(/trust|threat|affinity|secret|vault|\d/i);
      checked++;
    }
    expect(checked).toBeGreaterThan(0);
  }, 120_000);
});
