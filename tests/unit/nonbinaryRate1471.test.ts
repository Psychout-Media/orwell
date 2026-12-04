import { describe, it, expect } from "vitest";
import { startNewGame } from "../../src/engine/characterFactory";
import { generateDiversityLayer, repairDiversityLayer } from "../../src/engine/diversity";
import type { DiversityLayer, ProposedIdentityFacets } from "../../src/engine/diversity";
import { SeededRandom } from "../../src/adapters/random/SeededRandom";
import { hashSeed } from "../../src/engine/characterFactory";
import {
  MAX_NONBINARY, MIN_PER_BINARY_GENDER, nonbinaryRateForAge,
  NONBINARY_RATE_UNDER_30, NONBINARY_OR_TRANS_RATE_30_TO_49_UPPER_BOUND, NONBINARY_OR_TRANS_RATE_50_PLUS_UPPER_BOUND,
} from "../../src/engine/diversityConstants";
import { nameGenderOf } from "../../src/engine/data/nameGender";
import { GameSessionRegistry } from "../../src/composition/registry";

/**
 * ORW-1471 — whether a cast has a nonbinary houseguest, and who, is rolled from REAL age-specific U.S. rates
 * (Pew 2022, named constants in diversityConstants.ts) on the engine's own sub-stream. Before this, 10 of 11
 * saved casts had one (a model proposal was taken as it came; the engine's own deal gave 41% of casts).
 *
 * THE BAND (stated up front, not tuned to pass): over 2,000 seeded casts the share of casts with a nonbinary
 * houseguest must sit within [0.70 x E, 1.05 x E], and never above 0.30 ("about 3 in 10 at most"), where E is the
 * share the constants predict for the ages actually dealt: E = mean over casts of (1 - product(1 - rate(age))).
 * Upper edge: the rate itself plus sampling noise (one sigma of 2,000 casts is about 0.01). Lower edge, wider on
 * purpose: the locked binary floors (MIN_PER_BINARY_GENDER) refuse a conversion that would drop a binary below its
 * floor, and with the engine's name pool men sit exactly at the floor in about half of casts, which measured the
 * share about 20% under E. Both edges are far below today's 10 in 11 (0.91). The age spread: 50 to 80% of the
 * nonbinary houseguests are under 30 (the rates predict about 62%), 20 to 50% are 30 to 49 (about 38%), and under
 * 3% are 50 or older (the rate there is 0.3%).
 */
const N = 2000;
const LONG = 240_000;

const rateBand = (age: number): "u30" | "30-49" | "50+" => (age < 30 ? "u30" : age < 50 ? "30-49" : "50+");

interface Dealt { seed: number; npcs: ReturnType<typeof startNewGame>["npcs"] }
let cached: Dealt[] | null = null;
function casts(): Dealt[] {
  if (!cached) {
    cached = [];
    for (let seed = 1; seed <= N; seed++) cached.push({ seed, npcs: startNewGame({ seed, playerName: "The Player" }).npcs });
  }
  return cached;
}

function summarize(layers: DiversityLayer[]) {
  let castsWith = 0, predicted = 0;
  const nbAges = { u30: 0, "30-49": 0, "50+": 0 };
  let nbTotal = 0;
  for (const layer of layers) {
    const pubs = Object.values(layer.public);
    let none = 1;
    for (const p of pubs) none *= 1 - nonbinaryRateForAge(p.age);
    predicted += 1 - none;
    const nb = pubs.filter((p) => p.genderPresentation === "nonbinary");
    expect(nb.length).toBeLessThanOrEqual(MAX_NONBINARY);
    if (nb.length > 0) castsWith++;
    for (const p of nb) { nbAges[rateBand(p.age)]++; nbTotal++; }
  }
  return { share: castsWith / layers.length, expected: predicted / layers.length, nbAges, nbTotal };
}

function assertInBand(s: ReturnType<typeof summarize>, label: string) {
  expect(s.share, `${label}: share of casts with a nonbinary houseguest (expected ${s.expected.toFixed(3)})`).toBeGreaterThanOrEqual(0.7 * s.expected);
  expect(s.share, `${label}: share of casts with a nonbinary houseguest (expected ${s.expected.toFixed(3)})`).toBeLessThanOrEqual(1.05 * s.expected);
  expect(s.share, `${label}: at most 3 in 10`).toBeLessThanOrEqual(0.3);
  expect(s.share, `${label}: far from the old 10 in 11`).toBeLessThan(0.4);
  // Age spread: the younger band carries the larger share of nonbinary houseguests, in proportion to the rates, and
  // an age of 50 or more is close to never (the rate there is 0.3% and a cast has about 0.4 such houseguests).
  const young = s.nbAges.u30 / s.nbTotal, mid = s.nbAges["30-49"] / s.nbTotal, old = s.nbAges["50+"] / s.nbTotal;
  expect(young, `${label}: under-30 share of nonbinary houseguests`).toBeGreaterThan(0.5);
  expect(young, `${label}: under-30 share of nonbinary houseguests`).toBeLessThan(0.8);
  expect(mid, `${label}: 30-49 share`).toBeGreaterThan(0.2);
  expect(mid, `${label}: 30-49 share`).toBeLessThan(0.5);
  expect(old, `${label}: 50+ share`).toBeLessThan(0.03);
}

describe("ORW-1471 - the named rates", () => {
  it("are Pew 2022's, picked by age", () => {
    expect(NONBINARY_RATE_UNDER_30).toBe(0.03);
    expect(NONBINARY_OR_TRANS_RATE_30_TO_49_UPPER_BOUND).toBe(0.016);
    expect(NONBINARY_OR_TRANS_RATE_50_PLUS_UPPER_BOUND).toBe(0.003);
    expect(nonbinaryRateForAge(21)).toBe(0.03);
    expect(nonbinaryRateForAge(29)).toBe(0.03);
    expect(nonbinaryRateForAge(30)).toBe(0.016);
    expect(nonbinaryRateForAge(49)).toBe(0.016);
    expect(nonbinaryRateForAge(50)).toBe(0.003);
    expect(nonbinaryRateForAge(70)).toBe(0.003);
  });
});

describe("ORW-1471 - no proposal: 2,000 seeded casts", () => {
  it("the share with a nonbinary houseguest, and their age spread, sit inside the band around the rates", () => {
    const layers = casts().map((c) => generateDiversityLayer(c.seed, c.npcs));
    assertInBand(summarize(layers), "no proposal");
  }, LONG);

  it("is deterministic per seed", () => {
    for (const c of casts().slice(0, 40)) {
      expect(JSON.stringify(generateDiversityLayer(c.seed, c.npcs))).toBe(JSON.stringify(generateDiversityLayer(c.seed, c.npcs)));
    }
  });

  it("a nonbinary houseguest may keep a gendered given name, and that is recorded, never silent", () => {
    let withGendered = 0;
    for (const c of casts().slice(0, 600)) {
      const layer = generateDiversityLayer(c.seed, c.npcs);
      for (const n of c.npcs) {
        const p = layer.public[n.id]!;
        if (p.genderPresentation !== "nonbinary") { expect(p.nonbinaryKeepsGenderedName).toBeUndefined(); continue; }
        expect(p.name, "a nonbinary houseguest is never re-named").toBeUndefined();
        expect(p.nameCoheres).toBe(true);
        const gendered = nameGenderOf(n.name) !== "unisex";
        expect(p.nonbinaryKeepsGenderedName === true, `seed ${c.seed}`).toBe(gendered);
        if (gendered) withGendered++;
      }
    }
    expect(withGendered, "the roll is not restricted to unisex names").toBeGreaterThan(0);
  }, LONG);

  it("keeps the binary floors", () => {
    for (const c of casts().slice(0, 400)) {
      const pubs = Object.values(generateDiversityLayer(c.seed, c.npcs).public);
      expect(pubs.filter((p) => p.genderPresentation === "man").length).toBeGreaterThanOrEqual(MIN_PER_BINARY_GENDER);
      expect(pubs.filter((p) => p.genderPresentation === "woman").length).toBeGreaterThanOrEqual(MIN_PER_BINARY_GENDER);
    }
  }, LONG);
});

describe("ORW-1471 - the proposal path: a fake model that always proposes one nonbinary houseguest", () => {
  /** One nonbinary proposal per cast, at a houseguest chosen by the fake model's own stream (not by the engine's roll). */
  function alwaysOneNonbinary(c: Dealt): Record<string, ProposedIdentityFacets> {
    const rng = new SeededRandom(hashSeed(`${c.seed}:fake-model`));
    const pick = c.npcs[rng.int(c.npcs.length)]!;
    const out: Record<string, ProposedIdentityFacets> = {};
    for (const n of c.npcs) out[n.id] = { genderPresentation: n.id === pick.id ? "nonbinary" : (rng.next() < 0.5 ? "man" : "woman") };
    return out;
  }

  it("2,000 casts land in the same band as the engine's own deal (the proposal does not raise the odds)", () => {
    const layers = casts().map((c) => repairDiversityLayer(c.seed, c.npcs, alwaysOneNonbinary(c)));
    assertInBand(summarize(layers), "model always proposes one");
  }, LONG);

  it("a proposal is accepted only where the roll allows it: a nonbinary houseguest is always one the roll allowed", () => {
    const seen = { accepted: 0, refused: 0 };
    for (const c of casts().slice(0, 600)) {
      const proposal = alwaysOneNonbinary(c);
      const proposedId = Object.keys(proposal).find((id) => proposal[id]!.genderPresentation === "nonbinary")!;
      const layer = repairDiversityLayer(c.seed, c.npcs, proposal);
      // Re-derive the roll: one draw per houseguest, in cast order, on the dedicated stream, against the rate for the final age.
      const rng = new SeededRandom(hashSeed(`${c.seed}:diversity:nonbinary`));
      const allowed = new Set<string>();
      for (const n of c.npcs) if (rng.next() < nonbinaryRateForAge(layer.public[n.id]!.age)) allowed.add(n.id);
      const nb = c.npcs.filter((n) => layer.public[n.id]!.genderPresentation === "nonbinary").map((n) => n.id);
      for (const id of nb) expect(allowed.has(id), `seed ${c.seed}: ${id} is nonbinary but the roll did not allow it`).toBe(true);
      if (layer.public[proposedId]!.genderPresentation === "nonbinary") seen.accepted++; else seen.refused++;
    }
    expect(seen.refused, "most proposals are refused (the roll allows few)").toBeGreaterThan(seen.accepted);
    expect(seen.accepted, "and some are accepted").toBeGreaterThan(0);
  }, LONG);

  it("an all-nonbinary proposal still yields at most one, and only where allowed", () => {
    for (const c of casts().slice(0, 200)) {
      const all: Record<string, ProposedIdentityFacets> = {};
      for (const n of c.npcs) all[n.id] = { genderPresentation: "nonbinary" };
      const pubs = Object.values(repairDiversityLayer(c.seed, c.npcs, all).public);
      expect(pubs.filter((p) => p.genderPresentation === "nonbinary").length).toBeLessThanOrEqual(MAX_NONBINARY);
      expect(pubs.filter((p) => p.genderPresentation === "man").length).toBeGreaterThanOrEqual(MIN_PER_BINARY_GENDER);
      expect(pubs.filter((p) => p.genderPresentation === "woman").length).toBeGreaterThanOrEqual(MIN_PER_BINARY_GENDER);
    }
  }, LONG);
});

describe("ORW-1471 - a collision with a prior season's name does not 'correct' a nonbinary houseguest's gendered name", () => {
  it("the re-pick keeps the man's or woman's read of the name", () => {
    // The first seed whose nonbinary houseguest has a gendered given name.
    let found: { seed: number; id: string; given: string } | null = null;
    for (const c of casts()) {
      const layer = generateDiversityLayer(c.seed, c.npcs);
      const nb = c.npcs.find((n) => layer.public[n.id]!.genderPresentation === "nonbinary" && nameGenderOf(n.name) !== "unisex");
      if (nb) { found = { seed: c.seed, id: nb.id, given: nb.name.split(" ")[0]! }; break; }
    }
    expect(found, "a seed with a nonbinary houseguest on a gendered name").not.toBeNull();
    const { seed, id, given } = found!;
    const readBefore = nameGenderOf(given);
    const sb = new GameSessionRegistry().sandboxFor("orw1471-decollide");
    sb.session.createCharacter({ playerName: "The Player", seed });
    // The cast sampler already avoids prior names, so a collision reaches this pass only through a re-pick; drive the pass directly.
    (sb.session as unknown as { decollidePriorNames(seed: number, prior: string[]): void }).decollidePriorNames(seed, [`${given} Prior`]);
    const card = sb.session.getGameState().house.find((h) => h.id === id)!;
    expect(card.genderPresentation).toBe("nonbinary");
    expect(card.name.split(" ")[0], "the colliding given name was replaced").not.toBe(given);
    expect(nameGenderOf(card.name), "and the replacement reads the same way, not unisex").toBe(readBefore);
  }, LONG);
});
