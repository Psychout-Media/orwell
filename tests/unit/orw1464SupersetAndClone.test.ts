import { describe, it, expect } from "vitest";
import { provenEqual } from "../../src/domain/saveState";
import { cloneSession, fastClone } from "../../src/engine/sessionSnapshot";
import { SeededRandom } from "../../src/adapters/random/SeededRandom";
import { playMixGame } from "../support/houseMixDriver";

/**
 * ORW-1464 (second PR of the card; the per-key share on the live loop is parked on the card): the save checks and the snapshot clone stop paying for two whole-value strings per call.
 * (1) `provenEqual` (the saveState equality's fast first look) says TRUE only when the `JSON.stringify` compare would also say true, over random values with the awkward leaves (undefined, NaN, a
 *     Date, a Map, key order, arrays vs objects). A TRUE never contradicts the string compare; where it says false the caller still runs the string compare.
 * (2) The per-turn snapshot export is byte-identical to the old JSON round trip of the same state, over a long seeded played game: every top-level key of the snapshot equals its own
 *     `cloneSession` and the whole thing stringifies to the same bytes.
 */
function rnd(r: SeededRandom, depth: number): unknown {
  const t = Math.floor(r.next() * 12);
  if (depth > 3 || t < 3) return [0, 1, "a", "b", true, null, -1.5, 7][Math.floor(r.next() * 8)];
  if (t === 3) return undefined;
  if (t === 4) return Number.NaN;
  if (t === 5) return new Date(1_700_000_000_000 + Math.floor(r.next() * 3) * 1000);
  if (t === 6) return new Map([["k", Math.floor(r.next() * 2)]]);
  if (t < 9) { const n = Math.floor(r.next() * 4); return Array.from({ length: n }, () => rnd(r, depth + 1)); }
  const o: Record<string, unknown> = {};
  const keys = ["x", "y", "z", "w"].sort(() => (r.next() < 0.5 ? -1 : 1)).slice(0, Math.floor(r.next() * 4));
  for (const k of keys) o[k] = rnd(r, depth + 1);
  return o;
}
const str = (a: unknown): string | undefined => JSON.stringify(a);

describe("ORW-1464: provenEqual never says equal where the string compare says different", () => {
  it("over 4000 random pairs (and each value against a structural copy), TRUE implies the same JSON text", () => {
    const r = new SeededRandom(1464);
    let trues = 0;
    for (let i = 0; i < 4000; i++) {
      const a = rnd(r, 0);
      const b = i % 2 === 0 ? a : rnd(r, 0);
      const copy = i % 3 === 0 && a !== undefined ? structuredClone(a) : b;
      for (const [x, y] of [[a, b], [a, copy]] as const) {
        if (provenEqual(x, y)) { trues++; expect(str(x)).toBe(str(y)); }
      }
    }
    expect(trues, "positive control: the walk does say equal for equal values").toBeGreaterThan(500);
  });
  it("equal plain trees are proven; a changed leaf, a reordered key, a longer array and an array-vs-object are not", () => {
    expect(provenEqual({ a: [1, { b: "x" }], c: null }, { a: [1, { b: "x" }], c: null })).toBe(true);
    expect(provenEqual({ a: 1 }, { a: 2 })).toBe(false);
    expect(provenEqual({ a: 1, b: 2 }, { b: 2, a: 1 })).toBe(false);
    expect(provenEqual([1, 2], [1, 2, 3])).toBe(false);
    expect(provenEqual([], {})).toBe(false);
    expect(provenEqual(new Date(1), new Date(2))).toBe(false); // a Date is left to the string compare
    expect(provenEqual(Number.NaN, Number.NaN)).toBe(false);
  });
});

describe("ORW-1464: the per-turn snapshot is byte-identical to the JSON round trip over a long seeded game", () => {
  it("350 messages: every top-level key of the snapshot equals its own round trip, and so does the whole", async () => {
    let sess: { snapshot(): Record<string, unknown> } | undefined;
    await playMixGame(3, 350, { advanceEvery: 6, onStep: (s: unknown) => { sess = s as typeof sess; } } as never);
    const snap = sess!.snapshot();
    for (const k of Object.keys(snap)) expect(str(snap[k]), `key ${k}`).toBe(str(cloneSession(snap[k])));
    expect(str(snap)).toBe(str(cloneSession(snap)));
    expect(str(fastClone(snap))).toBe(str(cloneSession(snap)));
  }, 300_000);
});
