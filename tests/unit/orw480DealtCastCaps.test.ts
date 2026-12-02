/**
 * ORW-480: a cast dealt by the engine reads like a real casting group. Over 20 seeded casts no job sector or job head noun passes its
 * casting-director cap (castRealism.json), and no humor or energy dial sits on more cards than MAX_PER_SPREAD_DIAL. Before this, the
 * archetype lean put "warm" energy on up to 10 of 15 and one humor on 6, and one sector on up to 6 of 15 (16 of 20 casts over a cap).
 */
import { describe, expect, it } from "vitest";
import { generateHouse } from "../../src/engine/characterFactory";
import { SeededRandom } from "../../src/adapters/random/SeededRandom";
import { capFor, tagKind } from "../../src/domain/castRealism";
import * as voice from "../../src/engine/voice";

// the caps are stated here too, so a build without the spread fails instead of passing on an empty table
const SPREAD_CAPS: Record<string, number> = { humor: 4, energy: 4 };

const casts = Array.from({ length: 20 }, (_, s) => generateHouse(new SeededRandom(1000 + (s + 1) * 7919)).npcs);

function counts(values: string[]): Map<string, number> {
  const m = new Map<string, number>();
  for (const v of values) m.set(v, (m.get(v) ?? 0) + 1);
  return m;
}

describe("ORW-480: seeded engine casts hold the casting-director caps", () => {
  it("no job sector or job head noun past its cap in any of 20 seeded casts", () => {
    const over: string[] = [];
    casts.forEach((npcs, s) => {
      for (const kind of ["sector", "role"]) {
        const tags = npcs.flatMap((n) => tagKind(kind, { vocation: n.character.vocation }));
        for (const [v, c] of counts(tags)) if (v !== "other" && c > capFor(kind, v, npcs.length)) over.push(`cast ${s + 1}: ${kind} ${v} x${c}`);
      }
    });
    expect(over).toEqual([]);
  });

  it("the engine states the same spread caps", () => {
    expect((voice as unknown as { MAX_PER_SPREAD_DIAL?: unknown }).MAX_PER_SPREAD_DIAL).toEqual(SPREAD_CAPS);
  });

  it("no humor or energy dial on more cards than its cap in any of 20 seeded casts", () => {
    const over: string[] = [];
    casts.forEach((npcs, s) => {
      for (const [dial, cap] of Object.entries(SPREAD_CAPS)) {
        const vals = npcs.map((n) => String((n.character.voice as unknown as Record<string, string>)[dial]));
        for (const [v, c] of counts(vals)) if (c > cap) over.push(`cast ${s + 1}: ${dial} ${v} x${c}`);
      }
    });
    expect(over).toEqual([]);
  });
});
