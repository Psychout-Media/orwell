import { describe, it, expect } from "vitest";
import { chooseHourAction, type HourView } from "../../src/engine/houseLife";
import { HOUSE_LIFE } from "../../src/engine/houseLifeConstants";
import type { Agenda, AgendaCharacter } from "../../src/engine/agenda";
import type { Room } from "../../src/domain/house";

/** ORW-1784: a houseguest who is SURE of a belief passes it on when it pays them, paced by their own leakiness, to a recipient who is not hostile to them and not the subject's close bond. Roles only. */
const HOLDER = "npc:1", ALLY = "npc:2", RIVAL = "npc:3", ENEMY = "npc:4";
const char: AgendaCharacter = { archetype: "analyst", strategyStyle: "social", secretKinds: [] };
const base = (over: Partial<HourView> = {}): HourView => ({
  owner: HOLDER, character: char, agenda: { owner: HOLDER, goals: [], history: [], formedForWeek: 1 } as Agenda, habits: [], emotional: 0.5, room: "living-room" as Room,
  whereabouts: new Map<string, Room>([[HOLDER, "living-room"], [ALLY, "living-room"], [RIVAL, "kitchen"], [ENEMY, "living-room"]]),
  affinity: new Map([[ALLY, 0.8], [RIVAL, 0.2], [ENEMY, 0.1]]), threat: new Map([[RIVAL, 0.7]]),
  mates: [], nominees: [], timeOfDay: "afternoon", day: 3, hour: 14, inCompetition: false, candor: 0.7,
  sureOn: (t) => t === RIVAL, ...over,
});
const HOURS = 6000;
const leaksOf = (over: Partial<HourView>, seed = 7): Array<{ with: string[]; about?: string }> => {
  const out: Array<{ with: string[]; about?: string }> = [];
  for (let i = 0; i < HOURS; i++) { const a = chooseHourAction(base({ day: 1 + Math.floor(i / 12), hour: 8 + (i % 12), ...over }), seed); if (a.kind === "leak") out.push({ with: a.with, ...(a.about ? { about: a.about } : {}) }); }
  return out;
};

describe("ORW-1784: a sure belief leaks by the holder's nature", () => {
  it("a loose-lipped holder leaks clearly more often than a vault-type; the same everything else", () => {
    const loose = leaksOf({ leakiness: () => 0.9 }).length, vault = leaksOf({ leakiness: () => 0.1 }).length;
    expect(loose, `loose ${loose}, vault ${vault}`).toBeGreaterThan(vault * 3);
    expect(vault).toBeGreaterThan(0);
  });
  it("nothing to be sure of, or a house with no appetite for gossip, gives no leak", () => {
    expect(leaksOf({ leakiness: () => 0.9, sureOn: () => false })).toHaveLength(0);
    expect(leaksOf({ leakiness: () => 0.9, culture: { gossip: 0 } as never })).toHaveLength(0);
    expect(leaksOf({ leakiness: () => 0.9, sureOn: undefined })).toHaveLength(0);
  });
  it("the leak is told to a fit person in the room, about the subject", () => {
    const l = leaksOf({ leakiness: () => 0.9 });
    expect(l.length).toBeGreaterThan(0);
    for (const x of l) { expect(x.about).toBe(RIVAL); expect(x.with).toEqual([ALLY]); }
  });
  it("a recipient who is hostile to the teller gets no leak", () => {
    const only = { whereabouts: new Map<string, Room>([[HOLDER, "living-room"], [ENEMY, "living-room"], [RIVAL, "kitchen"]]), affinity: new Map([[ENEMY, HOUSE_LIFE.frictionAffinity - 0.05], [RIVAL, 0.2]]) };
    expect(leaksOf({ leakiness: () => 0.9, ...only })).toHaveLength(0);
  });
  it("a recipient who is the subject's close bond gets no leak", () => {
    expect(leaksOf({ leakiness: () => 0.9, bondOf: (a, b) => (a === RIVAL && b === ALLY ? HOUSE_LIFE.closeBond : 0) })).toHaveLength(0);
    expect(leaksOf({ leakiness: () => 0.9, bondOf: () => 0 }).length).toBeGreaterThan(0);
  });
  it("a subject in the room (who would overhear) gets no leak told about them", () => {
    const inRoom = new Map<string, Room>([[HOLDER, "living-room"], [ALLY, "living-room"], [RIVAL, "living-room"]]);
    expect(leaksOf({ leakiness: () => 0.9, whereabouts: inRoom })).toHaveLength(0);
  });
  it("nobody leaks about someone they like, but a rival or a disliked absent subject still can", () => {
    const FRIEND = "npc:5", NEUTRAL = "npc:6";
    const where = new Map<string, Room>([[HOLDER, "living-room"], [ALLY, "living-room"], [FRIEND, "kitchen"], [NEUTRAL, "kitchen"]]);
    const aff = new Map([[ALLY, 0.8], [FRIEND, 0.9], [NEUTRAL, HOUSE_LIFE.sureLeakAllyAffinity - 0.1]]);
    expect(leaksOf({ leakiness: () => 0.9, whereabouts: where, affinity: aff, threat: new Map(), sureOn: (t) => t === FRIEND })).toHaveLength(0);
    const disliked = leaksOf({ leakiness: () => 0.9, whereabouts: where, affinity: aff, threat: new Map(), sureOn: (t) => t === NEUTRAL });
    expect(disliked.length).toBeGreaterThan(0);
    for (const x of disliked) expect(x.about).toBe(NEUTRAL);
    expect(leaksOf({ leakiness: () => 0.9 }).length, "a rival (the base view)").toBeGreaterThan(0);
  });
});
