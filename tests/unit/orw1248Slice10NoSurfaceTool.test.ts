import { describe, it, expect } from "vitest";
import { readFileSync } from "node:fs";
import { READING_OWNED_LEVERS, buildSystemPrompt } from "../../src/engine/momentPrompts";
import { GameSessionAdapter } from "../../src/adapters/engine/GameSessionAdapter";

/** ORW-1248 (step 3, slice 10): the storyteller does not hold surfaceInformationTo when the reading call runs the turn; what a houseguest tells the player reaches their knowledge through the game's own pathways. Roles only. */
const game = new GameSessionAdapter();
game.createCharacter({ playerName: "The Player", seed: 7 });
const view = game.getGameState();
const flat = (s: string) => s.replace(/\s+/g, " ");
const prompt = (moment: string, l: object) => flat(buildSystemPrompt(moment, view, undefined, undefined, undefined, undefined, l));

describe("a storyteller without the knowledge-surfacing tool", () => {
  it("is in the reading-owned list; the glossary line and the prose that named it go in every moment, and stay without the flag", () => {
    expect(READING_OWNED_LEVERS).toContain("surfaceInformationTo");
    for (const moment of ["social", "default", "jury"]) expect(prompt(moment, { worldFirst: true, proseToolless: true })).not.toMatch(/\bsurfaceInformationTo\b/);
    const on = prompt("social", { worldFirst: true, proseToolless: true });
    expect(on).toContain("or the game moved it. The player can SUSPECT");
    expect(on).toContain("The game records the scenes, and moves what a houseguest lets the player in on into their knowledge.");
    expect(prompt("social", { worldFirst: true })).toMatch(/surfaceInformationTo when a houseguest/);
  });

  it("the lists agree", () => {
    const py = readFileSync("frontend/src/agent_tools.py", "utf8");
    const set = /NARRATOR_READING_OWNED_TOOLS = frozenset\(\{([\s\S]*?)\}\)/.exec(py)![1]!.replace(/#.*$/gm, "");
    expect([...set.matchAll(/"(\w+)"/g)].map((m) => m[1]).sort()).toEqual([...READING_OWNED_LEVERS].sort());
  });
});
