/**
 * ORW-1423: whether a houseguest was born outside the 50 states and DC, where, and the age they came.
 *
 * The rate is the share of the person's heritage, in their age band, born abroad (US Census Bureau ACS 2024 1-year PUMS,
 * reduced by `scripts/orw1423-build-born-abroad.py` to `data/world/born-abroad.json`; the record definitions are in the
 * file). The place comes from where that heritage's born-abroad adults were born, and the arrival age from when they came.
 * So the place always agrees with the heritage, and the cast-wide share follows the heritage mix rather than a flat rate.
 * Puerto Rican is the labelled exception: birth on the island, US citizens by birth (`island`).
 *
 * Dealt per houseguest on its own `${seed}:born-abroad:${id}` side stream, from the FINAL heritage and age, so no other
 * seeded value moves and a later identity fold that changes the heritage or age re-deals only this. Public and Vault-free:
 * where someone was born is a thing anyone says across the kitchen counter. DESCRIPTIVE ONLY: no mechanic reads it.
 */
import { SeededRandom } from "../adapters/random/SeededRandom";
import { hashSeed } from "./characterFactory";
import type { BornAbroad } from "./characterFactory";
export type { BornAbroad };
import table from "./data/world/born-abroad.json";

interface HeritageRow {
  bands: Record<string, { abroad: number; records: number }>;
  countries: Array<{ place: string; share: number }>;
  arrival: Record<string, number>;
  island?: boolean;
}

const HERITAGES = table.heritages as Record<string, HeritageRow>;
type Range = readonly [number, number];
const ARRIVAL_BANDS = table.arrivalBands as unknown as Record<string, Range>;
const BANDS = Object.entries(table.bands as unknown as Record<string, Range>);
const ARRIVAL = Object.entries(ARRIVAL_BANDS);

/** The cast age band an age falls in (the table's bands; past the last band counts as the last). */
export function bornAbroadBand(age: number): string {
  for (const [b, [lo, hi]] of BANDS) if (age >= lo && age <= hi) return b;
  return age < BANDS[0]![1][0] ? BANDS[0]![0] : BANDS[BANDS.length - 1]![0];
}

/** The sourced share of a heritage at an age born abroad (0 for a heritage the table does not hold). */
export function bornAbroadRate(heritage: string | undefined, age: number): number {
  const row = heritage ? HERITAGES[heritage] : undefined;
  return row?.bands[bornAbroadBand(age)]?.abroad ?? 0;
}

function pickShare<T>(rng: SeededRandom, items: ReadonlyArray<T>, share: (t: T) => number): T {
  const total = items.reduce((s, t) => s + share(t), 0);
  let r = rng.next() * total;
  for (const t of items) { r -= share(t); if (r < 0) return t; }
  return items[items.length - 1]!;
}

/** Deal one houseguest's birth place, or undefined when they were born in the 50 states. */
export function dealBornAbroad(seed: number, id: string, heritage: string | undefined, age: number): BornAbroad | undefined {
  const row = heritage ? HERITAGES[heritage] : undefined;
  if (!row || row.countries.length === 0) return undefined;
  const rng = new SeededRandom(hashSeed(`${seed}:born-abroad:${id}`));
  if (rng.next() >= bornAbroadRate(heritage, age)) return undefined;
  const place = pickShare(rng, row.countries, (c) => c.share).place;
  // The arrival band, kept only where it fits below the current age (a 21-year-old cannot have come at 30).
  const fits = ARRIVAL.filter(([, [lo]]) => lo < age);
  const [band] = pickShare(rng, fits, ([b]) => row.arrival[b] ?? 0);
  const [lo, hi] = ARRIVAL_BANDS[band]!;
  const top = Math.min(hi, age - 1);
  const arrivedAge = lo + Math.floor(rng.next() * (top - lo + 1));
  return { place, arrivedAge, ...(row.island ? { island: true as const } : {}) };
}

/** The public card line: "born in Mexico, came at 9" / "born in Puerto Rico, moved to the mainland at 19". */
export function bornAbroadLine(b: BornAbroad): string {
  return b.island ? `born in ${b.place}, moved to the mainland at ${b.arrivedAge}` : `born in ${b.place}, came to the US at ${b.arrivedAge}`;
}
