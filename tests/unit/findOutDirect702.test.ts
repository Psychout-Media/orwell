import { describe, it, expect } from "vitest";
import { nextStepFor, type HourView } from "../../src/engine/houseLife";
import { HOUSE_LIFE } from "../../src/engine/houseLifeConstants";
import type { Agenda, AgendaCharacter, Goal } from "../../src/engine/agenda";
import type { Room } from "../../src/domain/house";

/** ORW-702: finding something out about a stranger or an acquaintance means asking THEM (getting to know them: a bonding scene with the target); asking third parties is for a known rival or when the target is not here. Roles only. */
const HOLDER = "npc:1", TARGET = "npc:3", FRIEND = "npc:4", OTHER = "npc:5";
const char: AgendaCharacter = { archetype: "analyst", strategyStyle: "social", secretKinds: [] };
const find: Goal = { id: "g", owner: HOLDER, horizon: "week", kind: "find-out", target: TARGET, why: [{ kind: "character", weight: 1 }], test: { kind: "question-answered" } as never, commitment: 1, status: "active", formedDay: 1, formedWeek: 1 };
const view = (over: Partial<HourView> = {}, targetRoom: Room | null = "kitchen" as Room): HourView => ({
  owner: HOLDER, character: char, agenda: { owner: HOLDER, goals: [find], history: [], formedForWeek: 1 } as Agenda, habits: [], emotional: 0.5, room: "living-room" as Room,
  whereabouts: new Map<string, Room>([[HOLDER, "living-room"], [FRIEND, "living-room"], [OTHER, "living-room"], ...(targetRoom !== null ? [[TARGET, targetRoom] as const] : [])]),
  affinity: new Map([[FRIEND, 0.8], [OTHER, 0.5], [TARGET, 0.25]]), threat: new Map([[TARGET, 0.2]]),
  mates: [], nominees: [], timeOfDay: "afternoon", day: 3, hour: 14, inCompetition: false, candor: 0.7, ...over,
});
const stepsOf = (v: HourView): Array<{ kind: string; with: string[] }> => { const out: Array<{ kind: string; with: string[] }> = []; for (let i = 0; i < 40; i++) { const s = nextStepFor(find, v, (i + 0.5) / 40); if (s) out.push({ kind: s.kind, with: s.with }); } return out; };

describe("ORW-702: find-out asks a stranger directly", () => {
  it("a stranger target is asked directly, a bonding scene with them", () => {
    const s = stepsOf(view());
    expect(s.length).toBeGreaterThan(0);
    for (const x of s) { expect(x.kind).toBe("tell-stories"); expect(x.with).toEqual([TARGET]); }
  });
  it("an unsure belief about a stranger is asked about directly too", () => {
    for (const x of stepsOf(view({ unsureOn: () => true }))) expect(x.kind).toBe("tell-stories");
  });
  it("a known rival is asked about through third parties", () => {
    const s = stepsOf(view({ threat: new Map([[TARGET, HOUSE_LIFE.sureLeakRivalThreat]]) }));
    for (const x of s) { expect(x.kind).toBe("fish"); expect(x.with).not.toContain(TARGET); }
    expect(s.length).toBeGreaterThan(0);
  });
  it("someone already warm (an ally-level bond) is asked about through third parties", () => {
    for (const x of stepsOf(view({ affinity: new Map([[FRIEND, 0.8], [OTHER, 0.5], [TARGET, HOUSE_LIFE.sureLeakAllyAffinity]]) }))) expect(x.kind).toBe("fish");
  });
  it("a target who is not here is asked about through third parties", () => {
    const s = stepsOf(view({}, null));
    expect(s.length).toBeGreaterThan(0);
    for (const x of s) expect(x.kind).toBe("fish");
  });
});
