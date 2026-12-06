/**
 * ORW-1437: a houseguest born abroad who came to the US at 13 or older is given a name from their birth country (CC0
 * popular-names table, src/engine/data/world/birth-country-names.json); someone who came younger, a birth place the table does
 * not cover, or a houseguest presented as neither a man nor a woman keeps the SSA name. Ratchet over 200 seeded casts.
 */
import { describe, expect, it } from "vitest";
import { GameSessionAdapter } from "../../src/adapters/engine/GameSessionAdapter";
import { SeededRandom } from "../../src/adapters/random/SeededRandom";
import { birthCountryNameList, drawBirthCountryName, hasBirthCountryName, BIRTH_COUNTRY_NAME_MIN_ARRIVAL } from "../../src/engine/data/birthCountryNames";
import table from "../../src/engine/data/world/birth-country-names.json";
import { matchHouseguestName, parsePlayerPersonIntent } from "../../src/engine/playerMoveIntent";
import abroad from "../../src/engine/data/world/born-abroad.json";

const SEEDS = Array.from({ length: 200 }, (_, i) => 1000 + 7919 * i);
/** The share of eligible houseguests (came at 13+, a covered place, a man or a woman) whose given name is in their birth country's list. Measured 2026-12-04: 1.0. */
const MIN_ELIGIBLE_SHARE = 0.97;

type Npc = { id: string; name: string; character: { age: number; genderPresentation?: string; bornAbroad?: { place: string; arrivedAge: number; island?: true } } };

function playedCast(seed: number): Npc[] {
  const a = new GameSessionAdapter() as any;
  a.preSeedCast({ seed });
  const npcs = a.prewarm.npcs as Npc[];
  a.house = { player: { id: "player", name: "Player Role" }, npcs };
  a.applyEraNames(seed);
  return npcs;
}

const casts = SEEDS.map(playedCast);
const everyone = casts.flat();

describe("ORW-1437 birth-country given names", () => {
  it("the table covers only birth places the born-abroad deal uses, each with names for both sexes", () => {
    const places = new Set(Object.values(abroad.heritages as Record<string, { countries: Array<{ place: string }> }>).flatMap((h) => h.countries.map((c) => c.place)));
    for (const [p, v] of Object.entries(table.countries as Record<string, { F: string[]; M: string[] }>)) {
      expect(places.has(p), p).toBe(true);
      expect(v.F.length * v.M.length, p).toBeGreaterThan(0);
      for (const n of [...v.F, ...v.M]) expect(n, p).not.toMatch(/\s/);
    }
    for (const p of table.uncovered) expect(places.has(p), p).toBe(true);
  });

  it(`ratchet: at least ${MIN_ELIGIBLE_SHARE * 100}% of eligible adult arrivals over 200 seeded casts carry a birth-country name`, () => {
    const eligible = everyone.filter((n) => birthCountryNameList(n.character.bornAbroad, n.character.genderPresentation));
    expect(eligible.length).toBeGreaterThan(20);
    const hit = eligible.filter((n) => hasBirthCountryName(n.name.split(" ")[0]!, n.character.bornAbroad, n.character.genderPresentation));
    expect(hit.length / eligible.length).toBeGreaterThanOrEqual(MIN_ELIGIBLE_SHARE);
  });

  it("someone who came before 13 keeps the SSA name; names stay unique within each cast", () => {
    for (const cast of casts) {
      const given = cast.map((n) => n.name.split(" ")[0]!.toLowerCase());
      expect(new Set(given).size).toBe(given.length);
    }
    const young = everyone.filter((n) => n.character.bornAbroad && n.character.bornAbroad.arrivedAge < BIRTH_COUNTRY_NAME_MIN_ARRIVAL);
    expect(young.length).toBeGreaterThan(0);
    for (const n of young) expect(birthCountryNameList(n.character.bornAbroad, n.character.genderPresentation)).toBeUndefined();
  });

  it("the draw is deterministic, skips used names, and is undefined for an uncovered place or an unlisted gender", () => {
    const born = { place: "India", arrivedAge: 25 };
    const a = drawBirthCountryName(new SeededRandom(5), born, "woman", new Set());
    expect(drawBirthCountryName(new SeededRandom(5), born, "woman", new Set())).toBe(a);
    expect(drawBirthCountryName(new SeededRandom(5), born, "woman", new Set([a!]))).not.toBe(a);
    expect(drawBirthCountryName(new SeededRandom(5), { place: table.uncovered[0]!, arrivedAge: 25 }, "woman", new Set())).toBeUndefined();
    expect(drawBirthCountryName(new SeededRandom(5), born, "nonbinary", new Set())).toBeUndefined();
  });

  it("no entry is a fragment: every name starts with a capital letter and holds no space", () => {
    for (const [p, v] of Object.entries(table.countries as Record<string, { F: string[]; M: string[] }>)) for (const n of [...v.F, ...v.M]) expect(n, p).toMatch(/^[A-ZÀ-ɏ]\S+$/);
  });

  it("a name with an apostrophe is matched by its first name, with or without the mark", () => {
    const all = Object.values(table.countries as Record<string, { F: string[]; M: string[] }>).flatMap((v) => [...v.F, ...v.M]).filter((n) => /['’]/.test(n));
    expect(all.length).toBeGreaterThan(0);
    for (const n of all) {
      const roster = [{ name: `${n} Surname` }, { name: "Other Person" }];
      expect(matchHouseguestName(n, roster)?.name, n).toBe(roster[0]!.name);
      expect(matchHouseguestName(n.replace(/['’]/g, ""), roster)?.name, n).toBe(roster[0]!.name);
      expect(parsePlayerPersonIntent(`follow ${n}`, null), n).not.toBeNull();
    }
  });

  it("a confirmed restart that collides a teen or adult arrival's name with the prior roster re-draws a birth-country name", () => {
    let checked = 0;
    for (const seed of SEEDS.slice(0, 40)) {
      const a = new GameSessionAdapter() as any;
      a.preSeedCast({ seed });
      const npcs = a.prewarm.npcs as Npc[];
      a.house = { player: { id: "player", name: "Player Role" }, npcs };
      a.applyEraNames(seed);
      const n = npcs.find((x) => birthCountryNameList(x.character.bornAbroad, x.character.genderPresentation));
      if (!n) continue;
      const given = n.name.split(" ")[0]!;
      a.decollidePriorNames(seed, [`${given} Prior`]);
      const next = n.name.split(" ")[0]!;
      expect(next).not.toBe(given);
      expect(hasBirthCountryName(next, n.character.bornAbroad, n.character.genderPresentation), `${seed}`).toBe(true);
      checked++;
    }
    expect(checked).toBeGreaterThan(10);
  });
});
