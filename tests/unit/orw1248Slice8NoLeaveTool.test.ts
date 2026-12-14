import { describe, it, expect } from "vitest";
import { readFileSync } from "node:fs";
import { READING_OWNED_LEVERS, buildSystemPrompt } from "../../src/engine/momentPrompts";
import { GameSessionAdapter } from "../../src/adapters/engine/GameSessionAdapter";

/** ORW-1248 (step 3, slice 8): the storyteller does not hold requestSelfEviction when the reading call runs the turn; the reading raises the confirmation card. Roles only. */
const game = new GameSessionAdapter();
game.createCharacter({ playerName: "The Player", seed: 7 });
const view = game.getGameState();
const END = "• renderScene — narrate the current moment from the visible projection.";
const standing = (l: object) => { const f = buildSystemPrompt("social", view, undefined, undefined, undefined, undefined, l); return f.slice(0, f.indexOf(END) + END.length); };

describe("a storyteller without the scene-recording tool", () => {
  it("is in the reading-owned list; the glossary line goes with the tool and stays without the flag", () => {
    expect(READING_OWNED_LEVERS).toContain("requestSelfEviction");
    expect(standing({ worldFirst: true, proseToolless: true })).not.toMatch(/\brequestSelfEviction\b/);
    expect(standing({ worldFirst: true })).toMatch(/• requestSelfEviction — /);
  });

  it("the lists agree, the rule that only the player's confirm binds stays, and the reading raises the card", () => {
    expect(standing({ worldFirst: true, proseToolless: true })).toContain("Never treat their line as the confirmation");
    const py = readFileSync("frontend/src/agent_tools.py", "utf8");
    const set = /NARRATOR_READING_OWNED_TOOLS = frozenset\(\{([\s\S]*?)\}\)/.exec(py)![1]!.replace(/#.*$/gm, "");
    expect([...set.matchAll(/"(\w+)"/g)].map((m) => m[1]).sort()).toEqual([...READING_OWNED_LEVERS].sort());
    expect(readFileSync("frontend/src/reading_accusations.py", "utf8")).toContain("engine.request_self_eviction(");
    expect(readFileSync("frontend/src/reading_accusations.py", "utf8")).toContain("do not treat their line as the confirmation");
  });
});
