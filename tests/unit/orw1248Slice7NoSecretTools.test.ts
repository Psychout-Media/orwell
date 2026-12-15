import { describe, it, expect } from "vitest";
import { readFileSync } from "node:fs";
import { READING_OWNED_LEVERS, buildSystemPrompt } from "../../src/engine/momentPrompts";
import { GameSessionAdapter } from "../../src/adapters/engine/GameSessionAdapter";

/** ORW-1248 (step 3, slice 7): the storyteller holds neither exposeSecret nor tradeSecret when the reading call runs the turn; the reading puts the outing or trade to the game. Roles only. */
const game = new GameSessionAdapter();
game.createCharacter({ playerName: "The Player", seed: 7 });
const view = game.getGameState();
const END = "• renderScene — narrate the current moment from the visible projection.";
const standing = (l: object) => { const f = buildSystemPrompt("social", view, undefined, undefined, undefined, undefined, l); return f.slice(0, f.indexOf(END) + END.length); };

describe("a storyteller without the scene-recording tool", () => {
  it("is in the reading-owned list; the glossary line goes with the tool and stays without the flag", () => {
    expect(READING_OWNED_LEVERS).toContain("exposeSecret");
    expect(standing({ worldFirst: true, proseToolless: true })).not.toMatch(/\bexposeSecret\b/);
    expect(standing({ worldFirst: true })).toMatch(/• exposeSecret — /);
  });

  it("tradeSecret goes too; the lists agree; the reading puts a flagged bluff to the engine", () => {
    expect(READING_OWNED_LEVERS).toContain("tradeSecret");
    expect(standing({ worldFirst: true, proseToolless: true })).not.toMatch(/\btradeSecret\b/);
    const py = readFileSync("frontend/src/agent_tools.py", "utf8");
    const set = /NARRATOR_READING_OWNED_TOOLS = frozenset\(\{([\s\S]*?)\}\)/.exec(py)![1]!.replace(/#.*$/gm, "");
    expect([...set.matchAll(/"(\w+)"/g)].map((m) => m[1]).sort()).toEqual([...READING_OWNED_LEVERS].sort());
    const sec = readFileSync("frontend/src/reading_secrets.py", "utf8");
    expect(sec).toContain("expose_secret(bluff=True");
    expect(sec).toContain("trade_secret(npc, bluff=True");
  });
});
