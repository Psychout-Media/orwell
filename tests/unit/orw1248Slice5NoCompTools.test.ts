import { describe, it, expect } from "vitest";
import { readFileSync } from "node:fs";
import { BASE_GAME_MASTER_PROMPT, READING_OWNED_LEVERS, buildSystemPrompt } from "../../src/engine/momentPrompts";
import { GameSessionAdapter } from "../../src/adapters/engine/GameSessionAdapter";

/** ORW-1248 (step 3, slice 5): the storyteller holds neither runCompetition nor submitDecision when the reading call runs the turn, so its standing rules neither list them nor tell it to call them. Roles only. */
const game = new GameSessionAdapter();
game.createCharacter({ playerName: "The Player", seed: 7 });
const view = game.getGameState();
const END = "• renderScene — narrate the current moment from the visible projection.";
const standing = (l: object) => { const f = buildSystemPrompt("social", view, undefined, undefined, undefined, undefined, l); return f.slice(0, f.indexOf(END) + END.length); };
const flat = (s: string) => s.replace(/\s+/g, " ");

describe("a storyteller without the competition and decision tools", () => {
  const short = standing({ worldFirst: true, proseToolless: true });
  const long = standing({ worldFirst: true });

  it("is in the reading-owned list, and the glossary lines go with the tools", () => {
    expect(READING_OWNED_LEVERS).toContain("runCompetition");
    expect(READING_OWNED_LEVERS).toContain("submitDecision");
    expect(short).not.toMatch(/• runCompetition — /);
    expect(short).not.toMatch(/• submitDecision — /);
    expect(long).toMatch(/• runCompetition — /);
    expect(long).toMatch(/• submitDecision — /);
    expect(long.length - short.length).toBeGreaterThan(700);
  });

  it("names neither tool anywhere in its standing rules", () => {
    expect(short).not.toMatch(/\brunCompetition\b/);
    expect(short).not.toMatch(/\bsubmitDecision\b/);
  });

  it("keeps the rules: a card binds on the player's own confirm, nothing is invented from prose, a self-evict line is not the confirmation", () => {
    const f = flat(short);
    expect(f).toContain("decision card's confirm: present the choice and WAIT; never narrate past it. Never invent a choice from ambiguous prose.");
    expect(f).toContain("Never treat their line as the confirmation — only the player's own explicit confirmation binds it.");
    expect(f).toContain("until the game has handed it to you.");
    expect(f).toContain("A result is official, and a new week exists, only");
  });

  it("without the flag the text is unchanged (both tools and both rules stay)", () => {
    expect(flat(long)).toContain("NEVER submitDecision a confirmed self-evict yourself");
    expect(flat(long)).toContain("(submitDecision refuses them)");
  });

  it("is never needed: the engine's own seam names the lists as one, and a comp's approach has the act-first round and an engine default", () => {
    const py = readFileSync("frontend/src/agent_tools.py", "utf8");
    const set = /NARRATOR_READING_OWNED_TOOLS = frozenset\(\{([\s\S]*?)\}\)/.exec(py)![1]!.replace(/#.*$/gm, "");
    expect([...set.matchAll(/"(\w+)"/g)].map((m) => m[1])).toEqual(expect.arrayContaining(["runCompetition", "submitDecision"]));
    expect(readFileSync("frontend/src/act_first.py", "utf8")).toContain('COMP_KINDS = ("comp-intent", "comp-round")');
    expect(BASE_GAME_MASTER_PROMPT).toContain("runCompetition");
  });
});
