import { describe, it, expect } from "vitest";
import { readFileSync } from "node:fs";
import { SeededRandom } from "../../src/adapters/random/SeededRandom";
import { birthCountryNameList, drawBirthCountryName, hasBirthCountryName } from "../../src/engine/data/birthCountryNames";
import table from "../../src/engine/data/world/birth-country-names-by-decade.json";
import { NAMES_REFERENCE_YEAR } from "../../src/engine/data/worldNames";
import type { BornAbroad } from "../../src/engine/characterFactory";

/**
 * ORW-1517: a houseguest born abroad is dealt a name from their own BIRTH DECADE where the place's statistics office publishes one (Norway, Sweden, Ireland, Iceland), the nearest published decade otherwise
 * for that place, the recent-births list for a place without a table, and the SSA name for the places neither covers. Roles only; the names are real data (officially published), not invented lists.
 */
type Dec = Record<string, { F: string[]; M: string[] }>;
const places = table.places as unknown as Record<string, Dec>;
const born = (place: string, arrivedAge = 20): BornAbroad => ({ place, arrivedAge });
const ageBornIn = (year: number): number => NAMES_REFERENCE_YEAR - year;

describe("ORW-1517: foreign-born given names by birth decade", () => {
  it("the table covers the four places with a redistributable official source, each decade with a real list for both sexes", () => {
    expect(Object.keys(places).sort()).toEqual(["Iceland", "Ireland", "Norway", "Sweden"]);
    for (const [place, decades] of Object.entries(places)) {
      expect(Object.keys(decades).length, place).toBeGreaterThanOrEqual(2);
      for (const [dec, lists] of Object.entries(decades)) for (const sex of ["F", "M"] as const) {
        const l = lists[sex];
        expect(l.length, `${place} ${dec} ${sex}`).toBeGreaterThanOrEqual(20);
        expect(new Set(l).size, `${place} ${dec} ${sex} has no repeats`).toBe(l.length);
        for (const n of l) expect(n, `${place} ${dec}`).toMatch(/^[\p{L}']{2,}$/u);
      }
    }
  });

  it("a person is dealt from their own birth decade's list, and the decades differ", () => {
    const old = birthCountryNameList(born("Norway"), "man", ageBornIn(1956))!;
    const young = birthCountryNameList(born("Norway"), "man", ageBornIn(2004))!;
    expect(old).toEqual(places["Norway"]!["1950"]!.M);
    expect(young).toEqual(places["Norway"]!["2000"]!.M);
    expect(old).not.toEqual(young);
    const rng = new SeededRandom(7);
    const picked = Array.from({ length: 20 }, () => drawBirthCountryName(rng, born("Norway"), "man", new Set(), undefined, ageBornIn(1956))!);
    for (const n of picked) expect(places["Norway"]!["1950"]!.M).toContain(n);
  });

  it("a decade the place does not publish takes the nearest published one", () => {
    expect(birthCountryNameList(born("Sweden"), "woman", ageBornIn(1960))).toEqual(places["Sweden"]!["2000"]!.F); // Sweden publishes from 1998
    expect(birthCountryNameList(born("Iceland"), "woman", ageBornIn(2026))).toEqual(places["Iceland"]!["2020"]!.F);
  });

  it("Sweden is covered now (it used to keep the SSA name); a place with no source stays on the SSA name", () => {
    expect(birthCountryNameList(born("Sweden"), "woman", ageBornIn(1999))).toBeDefined();
    for (const p of ["Ghana", "Vietnam", "Somalia"]) expect(birthCountryNameList(born(p), "woman", ageBornIn(1990)), p).toBeUndefined();
  });

  it("a place with only the recent list keeps it (with or without an age); no age uses the recent list where there is one", () => {
    expect(birthCountryNameList(born("Mexico"), "man", ageBornIn(1975))).toBeDefined();
    expect(birthCountryNameList(born("Mexico"), "man")).toEqual(birthCountryNameList(born("Mexico"), "man", ageBornIn(1975)));
    expect(birthCountryNameList(born("Norway"), "man")).toBeDefined(); // the recent list
  });

  it("the ratchet's measure counts a name of any published decade of the person's place", () => {
    const first1950s = places["Norway"]!["1950"]!.M[0]!;
    expect(hasBirthCountryName(first1950s, born("Norway"), "man", ageBornIn(2004))).toBe(true);
    expect(hasBirthCountryName("Zzyzx", born("Norway"), "man", ageBornIn(2004))).toBe(false);
  });

  it("someone who came before 13 keeps the SSA name, whatever their birth decade", () => {
    expect(birthCountryNameList(born("Norway", 12), "man", ageBornIn(1970))).toBeUndefined();
  });

  it("every source is named with its licence in the table and in NOTICE", () => {
    const notice = readFileSync(new URL("../../NOTICE", import.meta.url), "utf8");
    for (const s of ["Statistics Norway", "Statistics Sweden", "Central Statistics Office", "Statistics Iceland"]) {
      expect(table._source, s).toContain(s);
      expect(notice, `NOTICE names ${s}`).toContain(s);
    }
    expect(notice).toMatch(/CC BY 4\.0/);
    expect(notice).toMatch(/CC0/);
  });

  it("review of #4369: a name only on the recent list still counts for a person whose age picks a decade list", () => {
    expect(birthCountryNameList(born("Iceland"), "man", ageBornIn(1980))).not.toContain("Atlas");
    expect(hasBirthCountryName("Atlas", born("Iceland"), "man", ageBornIn(1980))).toBe(true);
    expect(hasBirthCountryName("Atlas", born("Iceland", 12), "man", ageBornIn(1980))).toBe(false); // arrived before 13: the SSA name, so no birth-country name counts
  });
});
