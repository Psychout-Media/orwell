import { describe, it, expect } from "vitest";
import { GameSessionAdapter } from "../../src/adapters/engine/GameSessionAdapter";
import { GameSessionRegistry } from "../../src/composition/registry";
import { PLAYER } from "../../src/domain/ids";
import { chooseHourAction, ACTIONS, type HourView } from "../../src/engine/houseLife";
import { playMixGame } from "../support/houseMixDriver";

/** ORW-821 (Ryne 2026-12-08): a heavy day makes that night easy; nothing carries past the wake. Roles only. */
type Any = any; // eslint-disable-line @typescript-eslint/no-explicit-any

function game() {
  const s = new GameSessionRegistry().sandboxFor(`load-${Math.random()}`).session as GameSessionAdapter;
  s.createCharacter({ playerName: "The Player", seed: 7 });
  const x = s as unknown as Any;
  x.live.playedGame = true;
  const [a, b] = s.livingIds().filter((id) => id !== PLAYER);
  return { x, a: a!, b: b! };
}

const view = (over: Partial<HourView>): HourView => ({
  owner: "npc:1", day: 3, hour: 22, timeOfDay: "night", candor: 0.5, emotional: 0.5, room: "living-room",
  whereabouts: new Map([["npc:1", "living-room"], ["npc:2", "living-room"], ["npc:3", "living-room"]]),
  habits: [], mates: [], nominees: [], agenda: { goals: [{ id: "g1", kind: "get-them-out", target: "npc:3", drive: 1, status: "active" }] } as unknown as HourView["agenda"], inCompetition: false, character: { archetype: "floater", stats: { physical: 5, mental: 5, social: 5 } },
  affinity: new Map([["npc:2", 0.6], ["npc:3", 0.4]]), threat: new Map([["npc:2", 0.2], ["npc:3", 0.7]]),
  ...over,
} as HourView);

const pushy = (v: HourView): number => { // an agenda that wants somebody gone
  let n = 0;
  for (let seed = 1; seed <= 400; seed++) if (["information", "alliances", "attack", "safety"].includes(ACTIONS[chooseHourAction(v, seed).kind].family)) n++;
  return n;
};

describe("a heavy day makes that night easy (ORW-821)", () => {
  it("a spent houseguest pushes the game less at night, and not in the daytime", () => {
    expect(pushy(view({ spent: 1 }))).toBeLessThan(pushy(view({})) * 0.6);
    expect(pushy(view({ spent: 1, timeOfDay: "afternoon", hour: 15 }))).toBe(pushy(view({ timeOfDay: "afternoon", hour: 15 })));
  });

  it("fights (with each other or the player) add up, and three of them pull bedtime one hour at most", () => {
    const { x, a, b } = game();
    x.recordOffscreenScene(a, b, "conflict");
    const one = x.spentOf(a);
    expect(one).toBeGreaterThan(0);
    x.rememberPlayerScene([a], "conflict");
    expect(x.spentOf(a)).toBeGreaterThan(one);
    x.nightConflicts.set(b, 1);
    const bed = x.effectiveBedDepth(b);
    x.nightConflicts.set(b, 3);
    expect(x.effectiveBedDepth(b)).toBe(bed);
  });

  it("nothing carries into the next day", () => {
    const { x, a, b } = game();
    x.recordOffscreenScene(a, b, "conflict");
    x.live.dayNumber = (x.live.dayNumber ?? 1) + 1;
    expect(x.spentOf(a)).toBe(0);
  });

  it("at night the narrator is told who is spent, by name only; on a quiet night, nothing", () => {
    const { x, a } = game();
    x.presence = new Map([[PLAYER, "living-room"], [a, "living-room"]]);
    x.live.timeOfDay = "night";
    const line = (): string => String(x.getMomentPrompt({}).systemPrompt).split("\n").find((l: string) => l.startsWith("- SPENT FROM THE DAY")) ?? "";
    expect(line()).toBe("");
    for (let i = 0; i < 5; i++) x.addDayLoad(a, 0.2);
    expect(line()).toContain(x.nameOf(a));
    expect(line()).not.toMatch(/nominat|veto|fight|scheme|block/i);
  });

  it("played seasons: nights carry real load", async () => {
    let atNight = 0;
    let spent = 0;
    await playMixGame(1, 600, { advanceEvery: 6, stopAtWeek: 4, onStep: (s) => {
      const x = s as unknown as Any;
      if (x.live?.timeOfDay !== "night" && x.live?.timeOfDay !== "late-night") return;
      for (const id of (s as unknown as Any).livingIds() as string[]) if (x.spentOf(id) > 0) { atNight++; if (x.spentOf(id) >= 0.5) spent++; }
    } });
    console.log(`LOAD at night=${atNight} spent=${spent}`);
    expect(spent).toBeGreaterThan(0);
    expect(spent, "not everybody every night").toBeLessThan(atNight);
  }, 600_000);
});
