import { describe, it, expect } from "vitest";
import { readFileSync } from "node:fs";
import { READING_OWNED_LEVERS, buildSystemPrompt } from "../../src/engine/momentPrompts";
import { GameSessionAdapter } from "../../src/adapters/engine/GameSessionAdapter";

/** ORW-1248 (step 3, slice 6): the storyteller does not hold recordInteraction when the reading call runs the turn; the reading records the player's words with who was there and the after-reply scene belt covers the rest. Roles only. */
const game = new GameSessionAdapter();
game.createCharacter({ playerName: "The Player", seed: 7 });
const view = game.getGameState();
const END = "• renderScene — narrate the current moment from the visible projection.";
const standing = (l: object) => { const f = buildSystemPrompt("social", view, undefined, undefined, undefined, undefined, l); return f.slice(0, f.indexOf(END) + END.length); };

describe("a storyteller without the scene-recording tool", () => {
  it("is in the reading-owned list; the glossary line goes with the tool and stays without the flag", () => {
    expect(READING_OWNED_LEVERS).toContain("recordInteraction");
    expect(standing({ worldFirst: true, proseToolless: true })).not.toMatch(/\brecordInteraction\b/);
    expect(standing({ worldFirst: true })).toMatch(/• recordInteraction — /);
  });

  it("the lists agree, and the scene still has a recorder: the reading's own record and the after-reply belt", () => {
    const py = readFileSync("frontend/src/agent_tools.py", "utf8");
    const set = /NARRATOR_READING_OWNED_TOOLS = frozenset\(\{([\s\S]*?)\}\)/.exec(py)![1]!.replace(/#.*$/gm, "");
    expect([...set.matchAll(/"(\w+)"/g)].map((m) => m[1]).sort()).toEqual([...READING_OWNED_LEVERS].sort());
    expect(readFileSync("frontend/src/reading_dispose.py", "utf8")).toContain("engine.record_interaction(rec[\"words\"]");
    expect(readFileSync("frontend/src/agent_loop.py", "utf8")).toContain("async def _auto_record_scene(");
  });
});
