import { describe, it, expect } from "vitest";
import { GameSessionAdapter } from "../../src/adapters/engine/GameSessionAdapter";
import { renderGameContext, renderHardConstraints } from "../../src/engine/momentPrompts";
import { upcomingLine } from "../../src/engine/showBrief";
import type { GameStateView } from "../../src/ports/GameSession";

/** ORW-1219 - the premiere prompt states one set of facts: who is in the house, whether the player is, and what part of the day the next event is. */
function board(): GameStateView {
  const s = new GameSessionAdapter();
  s.createCharacter({ playerName: "P", seed: 5 });
  return s.getGameState();
}
const withEntrance = (v: GameStateView, entrance: unknown): GameStateView =>
  ({ ...v, premiere: { ...v.premiere!, entrance } }) as unknown as GameStateView;

describe("ORW-1219 (a) roster header follows the arrivals", () => {
  const v = board();
  it("precondition: the board carries whereabouts", () => expect(v.whereabouts).toBeTruthy());
  it("staged entrances: never says the whole cast is already in the house", () => {
    const ctx = renderGameContext(withEntrance(v, { stage: "entrances", index: 12, total: 16, playerPosition: 9, playerInside: true, arrivedNames: ["A"] }));
    expect(ctx).not.toContain("the whole cast is already in the house");
    expect(ctx).toContain("has not walked in yet is not in the house");
  });
  it("no entrance block: the old header is unchanged", () => {
    expect(renderGameContext(v)).toContain("the whole cast is already in the house");
  });
});

describe("ORW-1219 (b) the player is not seated before they walk in", () => {
  const out = withEntrance(board(), { stage: "entrances", index: 8, total: 16, playerPosition: 9, playerInside: false, arrivedNames: ["A"] });
  it("context and hard constraints say outside, never a room with company", () => {
    const ctx = renderGameContext(out);
    expect(ctx).toContain("OUTSIDE the front door");
    expect(ctx).not.toMatch(/Your room:/);
    expect(ctx).not.toMatch(/With you:/);
    const hc = renderHardConstraints(out)!;
    expect(hc).toContain("OUTSIDE the front door");
    expect(hc).not.toContain("The ONLY people with the player");
  });
  it("once the player is inside, the room and company lines return", () => {
    const inn = withEntrance(board(), { stage: "entrances", index: 9, total: 16, playerPosition: 9, playerInside: true, arrivedNames: ["A"] });
    expect(renderGameContext(inn)).toMatch(/Your room:/);
  });
});

describe("ORW-1219 (c) the premiere evening's next event is tomorrow", () => {
  it("daySchedule.tomorrow with no todaysEvent says tomorrow, never this afternoon (ORW-1251: said once, in the brief's upcoming line, not in the game context)", () => {
    const ds = { headerPhase: "evening", next: "hoh-competition", phase: "afternoon", due: false, tomorrow: true } as unknown as GameStateView["daySchedule"];
    const line = upcomingLine(ds)!;
    expect(line).toContain("tomorrow afternoon");
    expect(line).not.toContain("this afternoon");
    expect(renderGameContext({ ...board(), daySchedule: ds } as unknown as GameStateView)).not.toMatch(/COMING UP|this afternoon/);
  });
});
