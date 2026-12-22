import { describe, it, expect } from "vitest";
import { chooseHourAction, type HourView } from "../../src/engine/houseLife";
import { HOUSE_LIFE } from "../../src/engine/houseLifeConstants";
import type { Agenda, AgendaCharacter, Goal } from "../../src/engine/agenda";
import type { Room } from "../../src/domain/house";

/** ORW-702: a house whose goals are saturated (a get-them-out goal and several revenge goals, all pressing) still gives ordinary life its share of the hours: the goal-hour ceiling. Roles only. */
const HOLDER = "npc:1", A = "npc:2", B = "npc:3", C = "npc:4", D = "npc:5";
const char: AgendaCharacter = { archetype: "analyst", strategyStyle: "social", secretKinds: [] };
const goal = (kind: Goal["kind"], target: string, i: number): Goal => ({ id: `g${i}`, owner: HOLDER, horizon: "season", kind, target, why: [{ kind: "character", weight: 1 }], test: { kind: "survives-week" } as never, commitment: 0.95, status: "active", formedDay: 1, formedWeek: 1 });
const view = (over: Partial<HourView> = {}): HourView => ({
  owner: HOLDER, character: char, agenda: { owner: HOLDER, goals: [goal("get-them-out", A, 1), goal("revenge", B, 2), goal("revenge", C, 3), goal("revenge", D, 4)], history: [], formedForWeek: 1 } as Agenda, habits: [], emotional: 0.5, room: "living-room" as Room,
  whereabouts: new Map<string, Room>([[HOLDER, "living-room"], [A, "living-room"], [B, "living-room"], [C, "living-room"], [D, "living-room"]]),
  affinity: new Map([[A, 0.3], [B, 0.4], [C, 0.4], [D, 0.5]]), threat: new Map([[A, 0.7]]),
  mates: [], nominees: [], timeOfDay: "afternoon", day: 9, hour: 14, inCompetition: false, candor: 0.7, ...over,
});
const HOURS = 6000;
const lifeShare = (): number => {
  let life = 0;
  for (let i = 0; i < HOURS; i++) { const a = chooseHourAction(view({ day: 9 + Math.floor(i / 12), hour: 8 + (i % 12) }), 5 + (i % 7)); if (a.goalId === undefined) life++; }
  return life / HOURS;
};

describe("ORW-702: ordinary life keeps its share of a saturated house", () => {
  it("the ceiling is 0.55", () => { expect(HOUSE_LIFE.goalHourCeiling).toBe(0.55); });
  it("with four pressing goals, about 45% of the hours are ordinary life", () => {
    const share = lifeShare();
    expect(share, "ordinary life share of a saturated house (0.456 at ceiling 0.55, 0.404 at 0.6)").toBeGreaterThanOrEqual(0.43);
    expect(share).toBeLessThanOrEqual(0.5);
  });
});
