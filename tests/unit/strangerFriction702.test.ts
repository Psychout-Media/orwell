import { describe, it, expect } from "vitest";
import { chooseHourAction, type HourView } from "../../src/engine/houseLife";
import { HOUSE_LIFE } from "../../src/engine/houseLifeConstants";
import { RELATIONSHIP_CONSTANTS } from "../../src/engine/relationshipConstants";
import { CHORE_FEUD, feudStep } from "../../src/engine/choreFeud";
import type { Agenda, AgendaCharacter } from "../../src/engine/agenda";
import type { Room } from "../../src/domain/house";

/** ORW-702: strangers are not enemies. The friction line is the stranger baseline (a pair who have not yet bonded or clashed sit on it), and ordinary gossip about an absent person needs a partner warmer than the baseline. Roles only. */
const HOLDER = "npc:1", PARTNER = "npc:2", ABSENT = "npc:3";
const char: AgendaCharacter = { archetype: "hothead", strategyStyle: "aggressive", secretKinds: [] };
const base = (aff: number, over: Partial<HourView> = {}): HourView => ({
  owner: HOLDER, character: char, agenda: { owner: HOLDER, goals: [], history: [], formedForWeek: 1 } as Agenda, habits: [], emotional: 0.45, room: "living-room" as Room,
  whereabouts: new Map<string, Room>([[HOLDER, "living-room"], [PARTNER, "living-room"], [ABSENT, "kitchen"]]),
  affinity: new Map([[PARTNER, aff], [ABSENT, 0.3]]), threat: new Map([[ABSENT, 0.4]]),
  mates: [], nominees: [], timeOfDay: "afternoon", day: 2, hour: 14, inCompetition: false, candor: 0.7, ...over,
});
const HOURS = 4000;
const kindsAt = (aff: number): Record<string, number> => {
  const out: Record<string, number> = {};
  for (let i = 0; i < HOURS; i++) { const a = chooseHourAction(base(aff, { day: 1 + Math.floor(i / 12), hour: 8 + (i % 12) }), 11); out[a.kind] = (out[a.kind] ?? 0) + 1; }
  return out;
};

describe("ORW-702: strangers are not enemies", () => {
  it("the friction line is the stranger baseline", () => {
    expect(HOUSE_LIFE.frictionAffinity).toBe(RELATIONSHIP_CONSTANTS.baseline.affinity);
  });
  it("two strangers (affinity at the baseline) never have a chore fight and do not gossip about a third", () => {
    const k = kindsAt(RELATIONSHIP_CONSTANTS.baseline.affinity);
    expect(k["chore-fight"] ?? 0).toBe(0);
    expect(k["gossip"] ?? 0).toBe(0);
    expect((k["tell-stories"] ?? 0), "they get to know each other").toBeGreaterThan(0);
  });
  it("someone who has fallen below the baseline still clashes", () => {
    expect(kindsAt(0.05)["chore-fight"] ?? 0).toBeGreaterThan(0);
  });
  it("a partner who has warmed past the baseline is someone to gossip with", () => {
    expect(kindsAt(0.6)["gossip"] ?? 0).toBeGreaterThan(0);
  });
  it("a partner with no edge at all (never met, nothing recorded) reads as a stranger: no gossip, no chore fight", () => {
    const k: Record<string, number> = {};
    for (let i = 0; i < HOURS; i++) { const a = chooseHourAction(base(0, { affinity: new Map([[ABSENT, 0.3]]), day: 1 + Math.floor(i / 12), hour: 8 + (i % 12) }), 11); k[a.kind] = (k[a.kind] ?? 0) + 1; }
    expect(k["gossip"] ?? 0).toBe(0);
    expect(k["chore-fight"] ?? 0).toBe(0);
  });
  it("the feud's heat keeps its own scale: a stranger pair is as sore for a feud as before, and dislike grows as steeply below the line as before", () => {
    const stranger = { affinity: RELATIONSHIP_CONSTANTS.baseline.affinity, threat: RELATIONSHIP_CONSTANTS.baseline.threat };
    expect(feudStep(3, [stranger, stranger])).toBeCloseTo(3 + CHORE_FEUD.readWeight * (0.45 - RELATIONSHIP_CONSTANTS.baseline.affinity), 9);
    expect(feudStep(3, [stranger])).toBeGreaterThan(3);
    expect(HOUSE_LIFE.frictionScale).toBe(0.45);
  });
});
