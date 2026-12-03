/**
 * ORW-1423: a realistic share of houseguests born outside the 50 states and DC, where they were born agreeing with their
 * heritage. The rates are sourced (ACS 2024 1-year PUMS, src/engine/data/world/born-abroad.json); this file checks the deal
 * follows them, lands the cast near the public figure, and re-deals with the heritage.
 */
import { describe, expect, it } from "vitest";
import { generateHouse } from "../../src/engine/characterFactory";
import { SeededRandom } from "../../src/adapters/random/SeededRandom";
import { generateDiversityLayer } from "../../src/engine/diversity";
import { ALL_ETHNICITIES } from "../../src/engine/diversityConstants";
import { bornAbroadBand, bornAbroadLine, bornAbroadRate, dealBornAbroad } from "../../src/engine/bornAbroad";
import { GameSessionAdapter } from "../../src/adapters/engine/GameSessionAdapter";
import { renderGameContext } from "../../src/engine/momentPrompts";
import table from "../../src/engine/data/world/born-abroad.json";

const HERITAGES = table.heritages as Record<string, { countries: Array<{ place: string }>; island?: boolean }>;
const US_ADULTS = table.usAdults as Record<string, number>;
const SEEDS = Array.from({ length: 200 }, (_, i) => 1000 + 7919 * i);

interface Person { heritage: string; age: number; dealt: ReturnType<typeof dealBornAbroad> }
const people: Person[] = SEEDS.flatMap((seed) => {
  const { npcs } = generateHouse(new SeededRandom(seed));
  const div = generateDiversityLayer(seed, npcs);
  return npcs.map((n) => {
    const d = div.public[n.id]!;
    return { heritage: d.ethnicity, age: d.age, dealt: dealBornAbroad(seed, n.id, d.ethnicity, d.age) };
  });
});
const share = (f: (p: Person) => boolean): number => people.filter(f).length / people.length;

describe("ORW-1423 born abroad, over 200 seeded casts", () => {
  it("the table holds every heritage the game deals, each with at least one birth place", () => {
    for (const e of ALL_ETHNICITIES) expect(HERITAGES[e.heritage]?.countries.length, e.heritage).toBeGreaterThan(0);
  });

  it("the dealt share follows the sourced per-heritage rates (within 2 points)", () => {
    const expected = people.reduce((s, p) => s + bornAbroadRate(p.heritage, p.age), 0) / people.length;
    expect(Math.abs(share((p) => p.dealt !== undefined) - expected)).toBeLessThan(0.02);
  });

  it("the foreign-born share sits within 4 points of the ACS share for US adults of the same ages", () => {
    // Measured at build: 14.6% foreign-born (plus 0.9% born in Puerto Rico) against 16.5% of US adults at the cast's ages.
    // The gap is the heritage mix (the game's 20 heritages lean to groups with low foreign-born shares); the rates stay sourced.
    const foreign = share((p) => p.dealt !== undefined && !p.dealt.island);
    const us = people.reduce((s, p) => s + US_ADULTS[bornAbroadBand(p.age)]!, 0) / people.length;
    expect(Math.abs(foreign - us), `foreign-born ${foreign.toFixed(3)} vs US ${us.toFixed(3)}`).toBeLessThan(0.04);
  });

  it("the birth place is one of the heritage's own, the arrival is before today, and only Puerto Rican is the island case", () => {
    for (const p of people.filter((x) => x.dealt)) {
      const b = p.dealt!;
      expect(HERITAGES[p.heritage]!.countries.map((c) => c.place), p.heritage).toContain(b.place);
      expect(b.arrivedAge).toBeGreaterThanOrEqual(0);
      expect(b.arrivedAge).toBeLessThan(p.age);
      expect(b.island === true).toBe(HERITAGES[p.heritage]!.island === true);
      expect(bornAbroadLine(b)).toContain(b.place);
    }
  });

  it("is deterministic per seed and houseguest", () => {
    const { npcs } = generateHouse(new SeededRandom(SEEDS[3]!));
    const div = generateDiversityLayer(SEEDS[3]!, npcs);
    for (const n of npcs) {
      const d = div.public[n.id]!;
      expect(dealBornAbroad(SEEDS[3]!, n.id, d.ethnicity, d.age)).toEqual(dealBornAbroad(SEEDS[3]!, n.id, d.ethnicity, d.age));
    }
  });
});

describe("ORW-1423 born abroad on the played card", () => {
  it("the card carries the deal from the final heritage and age, and an identity fold that changes the heritage re-deals it", () => {
    const a = new GameSessionAdapter();
    const warm = a.preSeedCast({ seed: 4242 });
    const cardOk = (house: typeof warm.house, seed: number): void => {
      for (const h of house) expect(h.bornAbroad, h.id).toEqual(dealBornAbroad(seed, h.id, h.ethnicity, h.age!));
    };
    cardOk(warm.house, warm.seed);
    // Move one houseguest to the heritage with the highest born-abroad rate at their age and fold it.
    const target = warm.house[0]!;
    const heritage = ALL_ETHNICITIES.map((e) => e.heritage).filter((h) => h !== target.ethnicity)
      .sort((x, y) => bornAbroadRate(y, target.age!) - bornAbroadRate(x, target.age!))[0]!;
    a.recordCastIdentity({ facets: { [target.id]: { ethnicity: heritage } } });
    const after = a.preSeedCast({}).house;
    cardOk(after, warm.seed);
    expect(after.find((h) => h.id === target.id)!.ethnicity).toBe(heritage);
  });
});

describe("ORW-1423 born abroad persists", () => {
  it("a started season's houseguests keep their birth place through a save and restore, on the card the narrator reads", () => {
    const seed = 777;
    const s = new GameSessionAdapter();
    const v = s.createCharacter({ playerName: "The Player", seed });
    const before = v.house.map((h) => [h.id, h.bornAbroad]);
    expect(before.some(([, b]) => b !== undefined), "at least one houseguest born abroad on this seed").toBe(true);
    const again = new GameSessionAdapter();
    again.restore(JSON.parse(JSON.stringify(s.snapshot())));
    expect(again.getGameState().house.map((h) => [h.id, h.bornAbroad])).toEqual(before);
  });

  it("the narrator's roster line voices the stored birth place for a houseguest born abroad, and none for one born in the 50 states", () => {
    const view = new GameSessionAdapter().createCharacter({ playerName: "The Player", seed: 777 });
    const ctx = renderGameContext(view);
    for (const h of view.house.filter((x) => x.status === "active")) {
      const line = ctx.split("\n").find((l) => l.includes(`- ${h.name}`))!;
      if (h.bornAbroad) expect(line).toContain(bornAbroadLine(h.bornAbroad));
      else expect(line).not.toMatch(/born in |moved to the mainland/);
    }
  });
});
