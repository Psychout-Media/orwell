import { describe, it, expect } from "vitest";
import { GameSessionAdapter } from "../../src/adapters/engine/GameSessionAdapter";
import { renderGameContext, renderHardConstraints, BASE_GAME_MASTER_PROMPT } from "../../src/engine/momentPrompts";
import type { GameStateView } from "../../src/ports/GameSession";

/**
 * ORW-1244 (first slice: remove what is WRONG): two statements in one prompt must not disagree. Each case builds the state in which they did and asserts only the
 * correct statement is present. Roles only.
 */
function board(): GameStateView {
  const s = new GameSessionAdapter();
  s.createCharacter({ playerName: "P", seed: 5 });
  return s.getGameState();
}
const withEntrance = (v: GameStateView, entrance: unknown, extra: Record<string, unknown> = {}): GameStateView =>
  ({ ...v, ...extra, premiere: { ...v.premiere!, entrance } }) as unknown as GameStateView;
const staged = { stage: "entrances", index: 8, total: 16, playerPosition: 4, playerInside: true, arrivedNames: ["A"], headcount: "8 of 16 are inside (the player is one of them)" };

describe("item 1: who is inside (headcount and roster header agree with the staged entrances)", () => {
  const v = withEntrance(board(), staged, { unarrivedCount: 8 });
  it("precondition: whereabouts carry counts", () => expect(v.whereabouts?.counts).toBeTruthy());
  it("hard constraints do not say the whole house remains while the entrance block gives the inside count", () => {
    const hc = renderHardConstraints(v)!;
    expect(hc).not.toMatch(/In the house: \d+ people remain/);
  });
  it("once the entrances are over the house count is stated", () => {
    expect(renderHardConstraints(withEntrance(board(), { ...staged, stage: "done" }))!).toMatch(/In the house: \d+ people remain/);
    expect(renderHardConstraints(board())!).toMatch(/In the house: \d+ people remain/);
  });
  it("the roster header counts the houseguests listed, not the ones still outside", () => {
    const ctx = renderGameContext(v);
    expect(ctx).toContain(`The house (${v.house.length} other houseguests so far`);
    expect(ctx).not.toContain(`(${v.house.length + 8} other houseguests)`);
  });
  it("no entrance block: the roster header counts the whole house as before", () => {
    const plain = { ...board(), unarrivedCount: 0 } as GameStateView;
    expect(renderGameContext(plain)).toContain(`The house (${plain.house.length} other houseguests)`);
  });
});

describe("item 2: a stale since-you-spoke beat is not demanded on the player's own entrance", () => {
  const sinceSend = { arrived: ["A"], departed: ["B"], left: [] };
  const withSince = (v: GameStateView): GameStateView => ({ ...v, whereabouts: { ...v.whereabouts!, sinceSend } }) as unknown as GameStateView;
  it("the turn the player walks in: no SINCE YOU SPOKE line", () => {
    const ctx = renderGameContext(withSince(withEntrance(board(), { ...staged, playerJustEntered: true })));
    expect(ctx).not.toContain("SINCE YOU SPOKE");
  });
  it("only the walk-in turn hides it: the player's next message shows the beat again", () => {
    const s = new GameSessionAdapter();
    s.setPremiereEntrancesEnabled(true);
    s.createCharacter({ playerName: "P", seed: 5 });
    const priv = s as unknown as { playerTurnNo: number };
    const lastIsPlayer = (): boolean | undefined => s.premiereIntros()?.entrance?.playerJustEntered;
    for (let i = 0; i < 40 && !s.premiereIntros()?.entrance?.playerInside; i++) s.advanceGame();
    expect(s.premiereIntros()?.entrance?.playerInside, "the player has walked in").toBe(true);
    for (let i = 0; i < 40 && !lastIsPlayer() && s.premiereIntros()?.entrance?.stage === "entrances"; i++) s.advanceGame();
    expect(lastIsPlayer(), "the walk-in turn").toBe(true);
    priv.playerTurnNo++; // the player's next message
    expect(lastIsPlayer(), "a later turn, player still the latest entrant").toBeUndefined();
  });
  it("an ordinary turn still carries it", () => {
    expect(renderGameContext(withSince(board()))).toContain("SINCE YOU SPOKE");
  });
});

describe("item 6: the time rule and the bedtime note agree", () => {
  it("the no-time-skip rule names the game's own night result as the other sanctioned place", () => {
    expect(BASE_GAME_MASTER_PROMPT).toMatch(/LONE EXCEPTION[\s\S]{0,400}turnIn/);
    expect(BASE_GAME_MASTER_PROMPT).not.toMatch(/Outside a\s+`day-break` the ban stands/);
  });
  it("the paragraph reads as one statement: no orphaned fragment before the ban", () => {
    const flat = BASE_GAME_MASTER_PROMPT.replace(/\s+/g, " ");
    expect(flat).not.toMatch(/Outside an? these/);
    expect(flat).toContain("Outside those two game-handed results the ban stands");
  });
});

describe("item 7: the levers rule does not demand a call the game already made", () => {
  it("no blanket 'Never skip them'", () => {
    expect(BASE_GAME_MASTER_PROMPT).not.toContain("Never skip them");
  });
  it("the rule says once when a lever call is required and when it is not needed", () => {
    const flat = BASE_GAME_MASTER_PROMPT.replace(/\s+/g, " ");
    expect(flat).toContain("Call whenever the moment needs the game's answer; a call is not needed only when a note this turn says the game already made it");
    expect(flat.match(/not needed only when a note/g)).toHaveLength(1);
  });
});
