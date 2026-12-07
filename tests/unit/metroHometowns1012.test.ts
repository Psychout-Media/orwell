/**
 * ORW-1012 (owner: "Use metro areas"): a metro's residents outside every incorporated place are dealt as "outside <anchor city>, ST"
 * (src/engine/data/world/metro-outside.json), at their share of residents; incorporated towns are unchanged. 300 seeded casts of 15 with
 * the recent-seasons memory on, as the ORW-995 guard plays them.
 */
import { describe, it, expect } from "vitest";
import { SeededRandom } from "../../src/adapters/random/SeededRandom";
import { generateHouse } from "../../src/engine/characterFactory";
import { WORLD_PLACES } from "../../src/engine/data/worldPlaces";
import { PLACES, placeText } from "../../src/engine/shotCards";
import { emptyLedger, recordSeason, avoidSets, factsOfCast } from "../../src/domain/recentSeasons";

const placeOf = new Map(WORLD_PLACES.map((p) => [p.city, p]));
const outside = WORLD_PLACES.filter((p) => p.kind === "outside");
const TOTAL = WORLD_PLACES.reduce((a, p) => a + p.popK, 0);
const OUTSIDE_SHARE = (100 * outside.reduce((a, p) => a + p.popK, 0)) / TOTAL;
/** Tolerance, points of share: the ORW-995 size-class tolerance (about 3x the noise of 4,500 draws). */
const TOL = 4.0;

describe("ORW-1012 metro-area hometowns", () => {
  it("one 'outside <city>, ST' row per metro, weighted by residents outside incorporated places; no town is replaced or doubled", () => {
    expect(outside.length).toBeGreaterThan(370);
    for (const p of outside) { expect(p.city).toMatch(new RegExp(`^outside [^,/]+, ${p.state}$`)); expect(p.popK).toBeGreaterThanOrEqual(1); }
    expect(new Set(WORLD_PLACES.map((p) => p.city)).size).toBe(WORLD_PLACES.length);
    // incorporated residents (about 207M) plus these (about 95M) stay under the country's 335M: nobody is counted twice
    expect(TOTAL).toBeLessThan(310_000);
    expect(OUTSIDE_SHARE).toBeGreaterThan(28);
    expect(OUTSIDE_SHARE).toBeLessThan(35);
    // the job market is the anchor city's, not the outside residents' count
    expect(placeOf.get("outside Atlanta, GA")!.size).toBe("big-city");
  });

  it(`played casts draw metro hometowns within ${TOL} points of their share of residents`, () => {
    let n = 0, out = 0, ledger = emptyLedger();
    for (let i = 0; i < 300; i++) {
      const { npcs } = generateHouse(new SeededRandom(4242 + i * 7919), undefined, avoidSets(ledger));
      for (const h of npcs) {
        const p = placeOf.get(h.character.hometown!);
        if (!p) continue;
        n++; if (p.kind === "outside") out++;
      }
      ledger = recordSeason(ledger, factsOfCast(npcs.map((h) => ({ name: h.name, vocation: h.character.vocation, hometown: h.character.hometown }))));
    }
    expect(n).toBeGreaterThan(3000);
    expect(Math.abs((100 * out) / n - OUTSIDE_SHARE)).toBeLessThanOrEqual(TOL);
  });

  it("every shot-card place reads correctly for an outside hometown", () => {
    for (const place of PLACES) {
      const text = placeText(place, "outside Atlanta, GA");
      expect(text, place.id).not.toMatch(/\b(?:in|near|of) outside\b/);
      if (place.phrase.includes("{town}")) expect(text, place.id).toContain("outside Atlanta, GA");
    }
    const kitchen = PLACES.find((p) => p.id === "home-kitchen")!;
    expect(placeText(kitchen, "outside Atlanta, GA")).toContain("the person's own kitchen outside Atlanta, GA");
    expect(placeText(kitchen, "Atlanta, GA")).toContain("the person's own kitchen in Atlanta, GA");
  });
});
