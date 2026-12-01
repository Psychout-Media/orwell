import { describe, it, expect, beforeEach, afterEach, vi } from "vitest";
import { GameSessionRegistry } from "../../src/composition/registry";
import { renderGameContext } from "../../src/engine/momentPrompts";
import type { GameStateView } from "../../src/ports/GameSession";

/**
 * ORW-1219 (a)(b)(c) + ORW-1220: the premiere prompt must not contradict itself, and the turn the player walks in must tell the narrator to stage that entrance.
 * Each case takes the REAL view of a seeded premiere and overrides only the field under test. Roles only.
 */
beforeEach(() => { vi.stubEnv("ORWELL_PREMIERE_ENTRANCES", "1"); });
afterEach(() => { vi.unstubAllEnvs(); });

function premiereView(seed: number): GameStateView {
  const sb = new GameSessionRegistry().sandboxFor(`pc-1219-${seed}`);
  sb.session.setPremiereEntrancesEnabled(true);
  sb.session.createCharacter({ playerName: "The Player", seed });
  return sb.session.getGameState();
}
const withEntrance = (v: GameStateView, patch: Record<string, unknown>): GameStateView => {
  const pr = v.premiere as unknown as { entrance: Record<string, unknown> };
  return { ...v, premiere: { ...pr, entrance: { ...pr.entrance, ...patch } } } as unknown as GameStateView;
};

describe("ORW-1219 (a): the WHERE YOU ARE header does not claim the whole cast is in while arrivals are still staged", () => {
  it("entrances stage: no 'whole cast is already in the house'; the unstaged still-to-arrive are said to be outside", () => {
    const v = premiereView(11);
    expect(v.whereabouts, "precondition: whereabouts present").toBeTruthy();
    const ctx = renderGameContext(withEntrance(v, { stage: "entrances", index: 5, total: 16 }));
    expect(ctx).not.toContain("the whole cast is already in the house");
    expect(ctx).toContain("who have not walked in yet are not in the house");
  });
  it("a non-premiere house keeps the old header", () => {
    const v = premiereView(11);
    const ctx = renderGameContext({ ...v, premiere: undefined } as unknown as GameStateView);
    expect(ctx).toContain("the whole cast is already in the house");
  });
});

describe("ORW-1219 (b): a player who has not walked in is not seated in a room", () => {
  it("never says both 'Your room' and 'has NOT walked in yet'", () => {
    const v = premiereView(12);
    const ctx = renderGameContext(withEntrance(v, { stage: "entrances", index: 3, total: 16, playerInside: false, headcount: "3 of 16 are inside (the player has NOT walked in yet; they are not counted)" }));
    expect(ctx).toContain("has NOT walked in yet");
    expect(ctx).not.toMatch(/Your room:/);
    expect(ctx).toContain("not walked in");
  });
  it("once the player is inside the room line is back", () => {
    const v = premiereView(12);
    const ctx = renderGameContext(withEntrance(v, { stage: "entrances", index: 4, total: 16, playerInside: true }));
    expect(ctx).toMatch(/Your room:/);
  });
});

describe("ORW-1219 (c): the Day 1 evening says tomorrow, not this afternoon", () => {
  const ds = (extra: Record<string, unknown>) => ({ next: "hoh-competition", phase: "afternoon", due: false, minutesUntil: 60, ...extra });
  it("tomorrow flag with no todaysEvent reads TOMORROW afternoon", () => {
    const v = premiereView(13);
    const ctx = renderGameContext({ ...v, daySchedule: ds({ tomorrow: true }) } as unknown as GameStateView);
    const line = ctx.split("\n").find((l) => l.includes("COMING UP")) ?? "";
    expect(line).toContain("TOMORROW afternoon");
    expect(line).not.toContain("this afternoon");
  });
  it("without the tomorrow flag a same-day event is still 'this afternoon'", () => {
    const v = premiereView(13);
    const ctx = renderGameContext({ ...v, daySchedule: ds({}) } as unknown as GameStateView);
    expect(ctx.split("\n").find((l) => l.includes("COMING UP"))).toContain("this afternoon");
  });
});

describe("ORW-1220: the turn the player walks in tells the narrator to stage their entrance", () => {
  const tourOn = { stage: "entrances", index: 12, total: 16, playerPosition: 12, playerInside: true, playerJustEntered: true, tour: { open: true, everyoneIn: false } };
  it("tour open + playerJustEntered: the context carries THIS ARRIVAL IS THE PLAYER", () => {
    const ctx = renderGameContext(withEntrance(premiereView(14), tourOn));
    expect(ctx).toContain("THIS ARRIVAL IS THE PLAYER");
  });
  it("tour closed + playerJustEntered: same line (the old gate read a field the engine never sends)", () => {
    const ctx = renderGameContext(withEntrance(premiereView(14), { ...tourOn, tour: undefined }));
    expect(ctx).toContain("THIS ARRIVAL IS THE PLAYER");
  });
  it("already voiced: the entrance is not staged again", () => {
    const ctx = renderGameContext(withEntrance(premiereView(14), { ...tourOn, voiced: true }));
    expect(ctx).not.toContain("THIS ARRIVAL IS THE PLAYER");
  });
  it("an NPC arrival (no playerJustEntered) is never labelled as the player", () => {
    const ctx = renderGameContext(withEntrance(premiereView(14), { ...tourOn, playerJustEntered: undefined }));
    expect(ctx).not.toContain("THIS ARRIVAL IS THE PLAYER");
  });
});
