import { describe, it, expect } from "vitest";
import { startNewGame, hashSeed } from "../../src/engine/characterFactory";
import { generateDiversityLayer } from "../../src/engine/diversity";
import type { DiversityLayer, ProposedIdentityFacets } from "../../src/engine/diversity";
import { SeededRandom } from "../../src/adapters/random/SeededRandom";
import {
  MIN_QUEER, nonStraightRateForAge, LGBTQ_RATE_UNDER_30, LGBTQ_RATE_30_TO_49, LGBTQ_RATE_50_PLUS_UPPER_BOUND,
} from "../../src/engine/diversityConstants";
import type { Orientation } from "../../src/engine/diversityConstants";

/**
 * ORW-1499 — each houseguest's orientation is rolled from REAL U.S. rates by age (Gallup 2025, named constants in
 * diversityConstants.ts) on the engine's own sub-stream. Before this the deal was flat across ages: about 21% of
 * houseguests non-straight at every age, 22.6% at 50 and older (2,000 seeded casts, 30,000 houseguests); a model
 * proposal overrode the deal outright, so a model proposing everyone queer made 100% of the cast queer.
 *
 * THE BANDS (stated up front, not tuned to pass), over 2,000 seeded casts. The roll alone gives the rates; the
 * MIN_QUEER floor then lifts the casts that roll 0 or 1, youngest first, which adds to the under-30 share:
 *  - under 30: between the rate (0.23) and 0.31; 30 to 49: 0.08 to 0.13 (rate 0.10); 50+: under 0.06 (rate 0.03).
 *  - the whole cast: 0.14 to 0.21 (the rates predict about 0.16 for the ages dealt; the floor adds about 2 points).
 *  - under 30 is more than twice the 30-to-49 share (it was flat before).
 *  - a model that proposes every houseguest non-straight moves none of these shares.
 */
const N = 2000;

interface Dealt { seed: number; npcs: ReturnType<typeof startNewGame>["npcs"] }
let cached: Dealt[] | null = null;
function casts(): Dealt[] {
  if (!cached) {
    cached = [];
    for (let seed = 1; seed <= N; seed++) cached.push({ seed, npcs: startNewGame({ seed, playerName: "The Player" }).npcs });
  }
  return cached;
}

const orientationOf = (layer: DiversityLayer, id: string): Orientation =>
  layer.public[id]!.outOrientation ?? layer.privateOrientations[id] ?? "straight";

const band = (age: number): "u30" | "mid" | "old" => (age < 30 ? "u30" : age < 50 ? "mid" : "old");

function shares(layers: DiversityLayer[]) {
  const t = { u30: [0, 0], mid: [0, 0], old: [0, 0], all: [0, 0] };
  for (const layer of layers) {
    for (const [id, p] of Object.entries(layer.public)) {
      const ns = orientationOf(layer, id) !== "straight" ? 1 : 0;
      for (const k of ["all", band(p.age)] as const) { t[k][0]! += ns; t[k][1]! += 1; }
    }
  }
  const s = (k: keyof typeof t) => t[k][0]! / t[k][1]!;
  return { u30: s("u30"), mid: s("mid"), old: s("old"), all: s("all") };
}

function assertInBands(s: ReturnType<typeof shares>, label: string) {
  expect(s.u30, `${label}: under 30`).toBeGreaterThanOrEqual(LGBTQ_RATE_UNDER_30);
  expect(s.u30, `${label}: under 30`).toBeLessThanOrEqual(0.31);
  expect(s.mid, `${label}: 30 to 49`).toBeGreaterThanOrEqual(0.08);
  expect(s.mid, `${label}: 30 to 49`).toBeLessThanOrEqual(0.13);
  expect(s.old, `${label}: 50 and older`).toBeLessThan(0.06);
  expect(s.all, `${label}: whole cast`).toBeGreaterThanOrEqual(0.14);
  expect(s.all, `${label}: whole cast`).toBeLessThanOrEqual(0.21);
  expect(s.u30, `${label}: under 30 against 30 to 49`).toBeGreaterThan(2 * s.mid);
}

/** The engine's own roll, recomputed from its stream: who the roll allows to be non-straight. */
function allowedBy(seed: number, layer: DiversityLayer, ids: readonly string[]): Set<string> {
  const rng = new SeededRandom(hashSeed(`${seed}:diversity:orientation-rate`));
  const allowed = new Set<string>();
  for (const id of ids) {
    const roll = rng.next();
    rng.next(); // the word draw
    if (roll < nonStraightRateForAge(layer.public[id]!.age)) allowed.add(id);
  }
  return allowed;
}

describe("ORW-1499 - the named rates", () => {
  it("are Gallup 2025's, picked by age", () => {
    expect(LGBTQ_RATE_UNDER_30).toBe(0.23);
    expect(LGBTQ_RATE_30_TO_49).toBe(0.10);
    expect(LGBTQ_RATE_50_PLUS_UPPER_BOUND).toBe(0.03);
    expect(nonStraightRateForAge(21)).toBe(0.23);
    expect(nonStraightRateForAge(29)).toBe(0.23);
    expect(nonStraightRateForAge(30)).toBe(0.10);
    expect(nonStraightRateForAge(49)).toBe(0.10);
    expect(nonStraightRateForAge(50)).toBe(0.03);
  });
});

describe("ORW-1499 - orientation is rolled from real rates by age", () => {
  it("the engine's own deal sits in the bands over 2,000 casts", () => {
    assertInBands(shares(casts().map((c) => generateDiversityLayer(c.seed, c.npcs))), "engine deal");
  }, 120_000);

  it("a model that proposes every houseguest non-straight moves no share", () => {
    const plain = casts().map((c) => generateDiversityLayer(c.seed, c.npcs));
    const pushed = casts().map((c) => generateDiversityLayer(
      c.seed, c.npcs, Object.fromEntries(c.npcs.map((n) => [n.id, { orientation: "bisexual" } as ProposedIdentityFacets])),
    ));
    assertInBands(shares(pushed), "all-bisexual proposal");
    expect(shares(pushed)).toEqual(shares(plain));
  }, 120_000);

  it("a proposed non-straight word is kept only where the roll allows; elsewhere only the floor lifts anyone", () => {
    for (const c of casts().slice(0, 400)) {
      const ids = c.npcs.map((n) => n.id);
      const layer = generateDiversityLayer(c.seed, c.npcs, Object.fromEntries(ids.map((id) => [id, { orientation: "pansexual" } as ProposedIdentityFacets])));
      const allowed = allowedBy(c.seed, layer, ids);
      const rolledQueer = ids.filter((id) => allowed.has(id) || layer.public[id]!.genderPresentation === "nonbinary").length;
      for (const id of ids) {
        const o = orientationOf(layer, id);
        if (allowed.has(id)) expect(o, `seed ${c.seed}: the roll allows, the proposed word stands`).toBe("pansexual");
        else if (o !== "straight") expect(rolledQueer, `seed ${c.seed}: a non-straight houseguest the roll did not allow is a floor lift`).toBeLessThan(MIN_QUEER);
      }
    }
  }, 120_000);

  it("a proposal of straight does not block the roll (the engine deals the word)", () => {
    for (const c of casts().slice(0, 200)) {
      const plain = generateDiversityLayer(c.seed, c.npcs);
      const straight = generateDiversityLayer(c.seed, c.npcs, Object.fromEntries(c.npcs.map((n) => [n.id, { orientation: "straight" } as ProposedIdentityFacets])));
      expect(straight).toEqual(plain);
    }
  }, 60_000);

  it("the MIN_QUEER floor holds on every seed", () => {
    for (const c of casts()) {
      const layer = generateDiversityLayer(c.seed, c.npcs);
      const queer = Object.keys(layer.public).filter((id) => orientationOf(layer, id) !== "straight" || layer.public[id]!.genderPresentation === "nonbinary").length;
      expect(queer, `seed ${c.seed}`).toBeGreaterThanOrEqual(MIN_QUEER);
    }
  }, 120_000);

  it("is deterministic per seed", () => {
    for (const c of casts().slice(0, 50)) expect(generateDiversityLayer(c.seed, c.npcs)).toEqual(generateDiversityLayer(c.seed, c.npcs));
  });
});
