import { describe, it, expect } from "vitest";
import { nextStepFor, type HourView } from "../../src/engine/houseLife";
import { HOUSE_LIFE } from "../../src/engine/houseLifeConstants";
import type { Agenda, AgendaCharacter, Goal } from "../../src/engine/agenda";
import type { Room } from "../../src/domain/house";

/** ORW-702: getting someone out is read from the state (vote work, then the covert moves), never fished for: fish and test-a-rumor belong to find-out. Roles only. */
const HOLDER = "npc:1", HOH = "npc:2", TARGET = "npc:3", FRIEND = "npc:4", OTHER = "npc:5";
const char: AgendaCharacter = { archetype: "analyst", strategyStyle: "social", secretKinds: [] };
const goalOf = (kind: Goal["kind"]): Goal => ({ id: "g", owner: HOLDER, horizon: "week", kind, target: TARGET, why: [{ kind: "character", weight: 1 }], test: { kind: "survives-week" }, commitment: 1, status: "active", formedDay: 1, formedWeek: 1 });
const view = (g: Goal, over: Partial<HourView> = {}): HourView => ({
  owner: HOLDER, character: char, agenda: { owner: HOLDER, goals: [g], history: [], formedForWeek: 1 } as Agenda, habits: [], emotional: 0.5, room: "living-room" as Room,
  whereabouts: new Map<string, Room>([[HOLDER, "living-room"], [HOH, "hoh-room"], [TARGET, "kitchen"], [FRIEND, "living-room"], [OTHER, "living-room"]]),
  affinity: new Map([[FRIEND, 0.8], [OTHER, 0.5], [TARGET, 0.2], [HOH, 0.5]]), threat: new Map(),
  mates: [], nominees: [], timeOfDay: "afternoon", day: 3, hour: 14, inCompetition: false, candor: 0.7, ...over,
});
/** Every step the goal takes across the whole variant range (the step must not depend on a dealt roll). */
const kinds = (g: Goal, v: HourView): Set<string> => {
  const seen = new Set<string>();
  for (let i = 0; i < 60; i++) { const s = nextStepFor(g, v, (i + 0.5) / 60); if (s) seen.add(s.kind); }
  return seen;
};
const ONE = (k: string) => new Set([k]);

describe("ORW-702: the get-them-out step is read from the state", () => {
  const g = goalOf("get-them-out");
  it("with someone on the block (not the target) the holder counts votes", () => {
    // (the older rule keeps a minority of hours lobbying the HOH; the rest are the count)
    expect([...kinds(g, view(g, { hoh: HOH, nominees: [FRIEND] }))].sort()).toEqual(["campaign-against", "count-votes"]);
  });
  it("before nominations, with someone else holding the HOH, they work the HOH", () => {
    expect(kinds(g, view(g, { hoh: HOH }))).toEqual(ONE("campaign-against"));
  });
  it("as HOH themselves, a target with a close bond gets a wedge", () => {
    expect(kinds(g, view(g, { hoh: HOLDER, closestBondOf: () => HOUSE_LIFE.closeBond }))).toEqual(ONE("drive-a-wedge"));
  });
  it("as HOH, holding something on a target with no close bond, they leak it", () => {
    expect(kinds(g, view(g, { hoh: HOLDER, closestBondOf: () => 0.1, holdsOn: () => true }))).toEqual(ONE("leak"));
  });
  it("with nothing to go on, only then do they plant a story", () => {
    expect(kinds(g, view(g, { hoh: HOLDER }))).toEqual(ONE("plant"));
  });
  it("ORW-1758: a belief the holder is unsure of is tested before it is leaked; a sure one still leaks; a block still counts votes", () => {
    const own = { hoh: HOLDER, closestBondOf: () => 0.1, holdsOn: () => true };
    expect(kinds(g, view(g, { ...own, unsureOn: () => true }))).toEqual(ONE("test-a-rumor"));
    expect(kinds(g, view(g, { ...own, unsureOn: () => false }))).toEqual(ONE("leak"));
    expect([...kinds(g, view(g, { ...own, hoh: HOH, nominees: [FRIEND], unsureOn: () => true }))].sort()).toEqual(["campaign-against", "count-votes"]);
    expect(kinds(g, view(g, { hoh: HOLDER, unsureOn: () => true }))).toEqual(ONE("plant")); // nothing held: nothing to test
    // find-out with a target: an unsure belief about them is tested, otherwise fished for; with no target the rumour test is the step, as before
    const f = goalOf("find-out");
    const rival = { threat: new Map([[TARGET, 0.7]]) }; // ORW-702: a known rival is asked about through third parties (a stranger is asked directly, see findOutDirect702)
    expect(kinds(f, view(f, { ...rival, unsureOn: () => true }))).toEqual(ONE("test-a-rumor"));
    expect(kinds(f, view(f, { ...rival, unsureOn: () => false }))).toEqual(ONE("fish"));
    const nf = { ...f, target: undefined } as Goal;
    expect(kinds(nf, view(nf))).toEqual(ONE("test-a-rumor"));
  });
  it("never fishes or tests a rumour to get someone out (without an unsure belief); those are the find-out goal's steps", () => {
    for (const over of [{ hoh: HOH, nominees: [OTHER] }, { hoh: HOH }, { hoh: HOLDER }, { hoh: HOLDER, closestBondOf: () => 1 }, { hoh: HOLDER, holdsOn: () => true }] as Partial<HourView>[]) {
      const seen = kinds(g, view(g, over));
      expect(seen.has("fish")).toBe(false);
      expect(seen.has("test-a-rumor")).toBe(false);
    }
    expect([...kinds(goalOf("find-out"), view(goalOf("find-out"), { threat: new Map([[TARGET, 0.7]]) }))]).toEqual(["fish"]);
  });
  it("a revenge goal works the feud from the state too: a wedge on a close bond, a frame on a belief held, a planted story otherwise; never a dealt list or a fishing trip", () => {
    const r = goalOf("revenge");
    expect(kinds(r, view(r, { hoh: HOLDER, closestBondOf: () => HOUSE_LIFE.closeBond }))).toEqual(ONE("drive-a-wedge"));
    expect(kinds(r, view(r, { hoh: HOLDER, closestBondOf: () => 0.1, holdsOn: () => true }))).toEqual(ONE("frame"));
    expect(kinds(r, view(r, { hoh: HOLDER }))).toEqual(ONE("plant"));
  });
});
