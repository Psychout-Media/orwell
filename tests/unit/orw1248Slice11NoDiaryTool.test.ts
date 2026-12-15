import { describe, it, expect } from "vitest";
import { readFileSync } from "node:fs";
import { READING_OWNED_LEVERS, buildSystemPrompt } from "../../src/engine/momentPrompts";
import { GameSessionAdapter } from "../../src/adapters/engine/GameSessionAdapter";

/** ORW-1248 (step 3, slice 11): the storyteller does not hold diaryRoom when the reading call runs the turn; the player's diary window writes the confessional through its own route. Roles only. */
const game = new GameSessionAdapter();
game.createCharacter({ playerName: "The Player", seed: 7 });
const view = game.getGameState();
const flat = (s: string) => s.replace(/\s+/g, " ");
const prompt = (moment: string, l: object) => flat(buildSystemPrompt(moment, view, undefined, undefined, undefined, undefined, l));

describe("a storyteller without the diary tool", () => {
  it("is in the reading-owned list; the glossary line goes in every moment and stays without the flag", () => {
    expect(READING_OWNED_LEVERS).toContain("diaryRoom");
    for (const moment of ["social", "default", "jury"]) expect(prompt(moment, { worldFirst: true, proseToolless: true })).not.toMatch(/\bdiaryRoom\b/);
    expect(prompt("social", { worldFirst: true })).toMatch(/• diaryRoom — /);
  });

  it("the lists agree, and the diary window has its own route to the engine", () => {
    const py = readFileSync("frontend/src/agent_tools.py", "utf8");
    const set = /NARRATOR_READING_OWNED_TOOLS = frozenset\(\{([\s\S]*?)\}\)/.exec(py)![1]!.replace(/#.*$/gm, "");
    expect([...set.matchAll(/"(\w+)"/g)].map((m) => m[1]).sort()).toEqual([...READING_OWNED_LEVERS].sort());
    expect(readFileSync("frontend/routes/orwell_routes.py", "utf8")).toContain("orwell_engine.diary_room(body.entry.strip()");
  });
});
