import { describe, it, expect } from "vitest";
import { GameSessionAdapter } from "../../src/adapters/engine/GameSessionAdapter";
import { buildSystemPrompt } from "../../src/engine/momentPrompts";
import type { GameStateView } from "../../src/ports/GameSession";

/** ORW-1297 (TC-3.9) slice 3: under world first the narrator prompt says the game moves the beats and the lever is not given; off, the prompt is byte-identical. Roles only. */
const v = (): GameStateView => new GameSessionAdapter().createCharacter({ playerName: "P", seed: 11 });
const MARK = "THE GAME MOVES THE BEATS";

describe("the narrator is not given advanceGame under world first", () => {
  it("the world-first prompt ends with the override line", () => {
    const p = buildSystemPrompt("nominations", v(), undefined, undefined, undefined, undefined, { worldFirst: true });
    expect(p).toContain(MARK);
    expect(p.indexOf(MARK)).toBeGreaterThan(p.indexOf("advanceGame"));
  });
  it("off, the prompt is byte-identical to before", () => {
    const off = buildSystemPrompt("nominations", v());
    expect(off).not.toContain(MARK);
    expect(buildSystemPrompt("nominations", v(), undefined, undefined, undefined, undefined, { worldFirst: false })).toBe(off);
  });
});
