import { describe, it, expect } from "vitest";
import { ROUTINE_CHANGE, activeRoutines, changeRoutines, routineKey, routineNow } from "../../src/engine/routineLife";
import { upBeforeTheCall, type Routine } from "../../src/engine/routines";
import { changedRoutine, ROUTINE_ROOMS } from "../../src/engine/houseLife";
import type { AgendaCharacter } from "../../src/engine/agenda";

/** ORW-980 / spec 0209: routines change as the houseguest changes, additively (a retired flag and a new row; never an overwrite or a thinning). Roles only. */
const r = (o: Partial<Routine> = {}): Routine => ({ slot: "morning", place: "kitchen", action: "cook", company: "alone", strength: 1, source: "floor", ...o });
const pair = (): Routine[] => [r(), r({ slot: "night", place: "living-room", action: "mull" })];
const moved = (gone: Routine): Routine => ({ ...gone, place: "backyard" });
const char: AgendaCharacter = { archetype: "analyst", strategyStyle: "social", secretKinds: [] };

describe("changeRoutines: one set aside, one taken up, nothing removed or rewritten", () => {
  it("flags one row with the week, adds one new row, and every earlier row is otherwise untouched", () => {
    const rs = pair(), before = rs.map((x) => ({ ...x }));
    const out = changeRoutines(rs, 2, () => 0.5, (gone) => moved(gone));
    expect(out).toBeDefined();
    expect(rs).toHaveLength(3);
    rs.slice(0, 2).forEach((x, i) => { const { retiredWeek, ...rest } = x; expect(rest).toEqual(before[i]); expect(retiredWeek === undefined || retiredWeek === 2).toBe(true); });
    expect(rs.filter((x) => x.retiredWeek === 2)).toHaveLength(1);
    expect(rs[2]).toMatchObject({ sinceWeek: 2 });
    expect(activeRoutines(rs)).toHaveLength(2);
  });
  it("a set-aside routine never pulls and never makes an early riser; the new one does", () => {
    const rs = [r(), r({ slot: "night", place: "living-room", action: "mull", company: "a-regular" })];
    changeRoutines(rs, 1, () => 0.5, (gone) => moved(gone));
    expect(rs[1]!.retiredWeek, "a routine kept with a regular goes first").toBe(1);
    expect(routineNow(rs, "night", false, () => 0)).toMatchObject({ place: "backyard", action: "mull" });
    const onlyMorning = [r(), r({ slot: "night", action: "mull", place: "living-room" })];
    changeRoutines(onlyMorning, 1, (k) => (k.includes("morning") ? 1 : 0), (gone) => ({ ...gone, slot: "evening" }));
    expect(onlyMorning[0]!.retiredWeek).toBe(1);
    expect(routineNow(onlyMorning, "morning", false, () => 0)).toBeUndefined();
    expect(upBeforeTheCall(onlyMorning), "the set-aside morning routine no longer gets them up").toBe(false);
  });
  it("once a week, at most the season's changes, nothing to spare or nothing new => no change", () => {
    const rs = pair();
    expect(changeRoutines(rs, 3, () => 0.5, (g) => ({ ...g, place: "backyard" }))).toBeDefined();
    expect(changeRoutines(rs, 3, () => 0.5, (g) => ({ ...g, place: "dining-room" })), "same week").toBeUndefined();
    expect(changeRoutines(rs, 4, () => 0.5, (g) => ({ ...g, place: "dining-room" }))).toBeDefined();
    expect(changeRoutines(rs, 5, () => 0.5, (g) => ({ ...g, place: "patio" as never })), "season cap").toBeUndefined();
    expect(rs.filter((x) => x.retiredWeek !== undefined)).toHaveLength(ROUTINE_CHANGE.perSeason);
    expect(changeRoutines([r()], 1, () => 0.5, (g) => moved(g)), "one routine: nothing to spare").toBeUndefined();
    const none = pair();
    expect(changeRoutines(none, 1, () => 0.5, () => undefined), "nothing to take up").toBeUndefined();
    expect(none.every((x) => x.retiredWeek === undefined), "no half change").toBe(true);
  });
});

describe("changedRoutine: the same act elsewhere or at another time, else a new act", () => {
  it("an act with no usual place moves to another shared room at the same time", () => {
    const gone = r({ action: "mull", place: "living-room", slot: "evening" });
    const n = changedRoutine(gone, char, "npc:1", 7, 2, new Set(["mull"]))!;
    expect(n).toMatchObject({ action: "mull", slot: "evening", source: "floor", strength: gone.strength });
    expect(n.place).not.toBe("living-room");
    expect(ROUTINE_ROOMS).toContain(n.place);
    expect(changedRoutine(gone, char, "npc:1", 7, 2, new Set(["mull"]))).toEqual(n);
  });
  it("an act with a usual place moves to another of its own times", () => {
    const n = changedRoutine(r({ action: "cook", slot: "morning" }), char, "npc:1", 7, 2, new Set(["cook"]))!;
    expect(n).toMatchObject({ action: "cook", place: "kitchen", slot: "evening" });
  });
  it("an act with one place and one time gives way to an act they never kept", () => {
    const n = changedRoutine(r({ action: "game-of-cards", place: "dining-room", slot: "evening" }), char, "npc:1", 7, 2, new Set(["game-of-cards", "cook"]))!;
    expect(["game-of-cards", "cook"]).not.toContain(n.action);
    expect(routineKey(n)).toBeTruthy();
  });
});
