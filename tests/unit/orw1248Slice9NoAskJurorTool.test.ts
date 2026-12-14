import { describe, it, expect } from "vitest";
import { readFileSync } from "node:fs";
import { READING_OWNED_LEVERS, buildSystemPrompt } from "../../src/engine/momentPrompts";
import { GameSessionAdapter } from "../../src/adapters/engine/GameSessionAdapter";

/** ORW-1248 (step 3, slice 9): the storyteller does not hold askJuror when the reading call runs the turn; the reading puts the player's question to a juror to the game. Roles only. */
const game = new GameSessionAdapter();
game.createCharacter({ playerName: "The Player", seed: 7 });
const view = game.getGameState();
const flat = (s: string) => s.replace(/\s+/g, " ");
const prompt = (moment: string, l: object) => flat(buildSystemPrompt(moment, view, undefined, undefined, undefined, undefined, l));

describe("a storyteller without the juror-question tool", () => {
  it("is in the reading-owned list; the line goes with the tool in every part of the prompt, and stays without the flag", () => {
    expect(READING_OWNED_LEVERS).toContain("askJuror");
    const on = prompt("jury", { worldFirst: true, proseToolless: true });
    expect(on).not.toMatch(/\baskJuror\b/);
    expect(on).toContain("hands you the answer as a note");
    expect(on).toContain("When the note says the jurors are done for the day, say so plainly and in the scene");
    expect(prompt("jury", { worldFirst: true })).toMatch(/call askJuror/);
    const approach = flat(buildSystemPrompt("jury", { ...view, juryNews: { approach: { id: "juror-x", name: "A Juror" }, news: [] } } as never, undefined, undefined, undefined, undefined, { worldFirst: true, proseToolless: true }));
    expect(approach).toContain("when the player answers, the game hands you what they share as a note.");
    expect(approach).not.toMatch(/\baskJuror\b/);
  });

  it("the lists agree and the reading puts the question to the engine", () => {
    const py = readFileSync("frontend/src/agent_tools.py", "utf8");
    const set = /NARRATOR_READING_OWNED_TOOLS = frozenset\(\{([\s\S]*?)\}\)/.exec(py)![1]!.replace(/#.*$/gm, "");
    expect([...set.matchAll(/"(\w+)"/g)].map((m) => m[1]).sort()).toEqual([...READING_OWNED_LEVERS].sort());
    expect(readFileSync("frontend/src/reading_accusations.py", "utf8")).toContain("engine.ask_juror(");
  });
});
