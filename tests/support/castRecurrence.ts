// ORW-508 / ORW-533: the recurrence measure shared by the cast ratchet (tests/unit/poolRecurrence508.test.ts) and the job realism test.
import table from "../../src/domain/poolRecurrence.json";

export type Cast = Record<string, string[]>;

/** The ratchet's seeded casts: seeds 1000 + 7919 i. */
export const SEEDS = Array.from({ length: table.casts }, (_, i) => 1000 + i * 7919);

export function measure(casts: Cast[], field: string) {
  const per = casts.map((c) => c[field] ?? []);
  const all = per.flat();
  const counts = new Map<string, number>();
  for (const v of all) counts.set(v, (counts.get(v) ?? 0) + 1);
  const inCasts = new Map<string, number>();
  for (const vs of per) for (const v of new Set(vs)) inCasts.set(v, (inCasts.get(v) ?? 0) + 1);
  let shared = 0;
  for (let i = 0; i + 1 < per.length; i++) { const b = new Set(per[i + 1]); for (const v of new Set(per[i])) if (b.has(v)) shared++; }
  return {
    distinct: counts.size,
    topShare: Math.max(...counts.values()) / all.length,
    castPresenceMax: Math.max(...inCasts.values()) / per.length,
    sharedConsecutive: shared / (per.length - 1),
  };
}
