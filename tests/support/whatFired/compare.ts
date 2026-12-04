import type { TraceRow } from "./player";

/** ORW-729: the save/restart comparer. Two traces of the same seeded season: the first row that differs is a finding. Pure; no game content (rows are counts and hashes). */
export interface Difference { at: number; field: "events" | "last-event" | "state" | "narrator-view" | "length" }

/** `narratorView: false` skips the narrator-view hash (ORW-1196): the restart comparison, where a reload may legitimately re-issue view counters, judges events and saved state only. */
export function firstDifference(a: readonly TraceRow[], b: readonly TraceRow[], opts: { narratorView?: boolean } = {}): Difference | null {
  const nv = opts.narratorView !== false;
  const n = Math.min(a.length, b.length);
  for (let i = 0; i < n; i++) {
    const x = a[i]!, y = b[i]!;
    if (x.ev !== y.ev) return { at: x.i, field: "events" };
    if (x.last !== y.last) return { at: x.i, field: "last-event" };
    if (x.st !== undefined && y.st !== undefined && x.st !== y.st) return { at: x.i, field: "state" };
    if (nv && x.nv !== undefined && y.nv !== undefined && x.nv !== y.nv) return { at: x.i, field: "narrator-view" }; // ORW-1196
  }
  if (a.length !== b.length) return { at: n, field: "length" };
  return null;
}

/** Seeded restart points: spread over the first 90% of the season so the restart lands mid-play, never in the last message. Deterministic per (seed, count). */
export function restartPoints(seed: number, count: number, seasonMessages: number): number[] {
  let s = (seed * 2654435761) >>> 0;
  const next = (): number => { s = (Math.imul(s, 1664525) + 1013904223) >>> 0; return s / 4294967296; };
  const hi = Math.max(2, Math.floor(seasonMessages * 0.9));
  return Array.from({ length: count }, () => 1 + Math.floor(next() * (hi - 1))).sort((x, y) => x - y);
}

/**
 * What a restart difference MEANS. The engine's two stateful seeded streams, the tick cadence anchors and the play-clock are part of the save (ORW-730), so a restarted season is normally byte-identical to the uninterrupted one. "continues-differently" is what remains (reported, but kept apart): state a refused action changed in memory and no commit saved before the restart. "state-lost" is the finding that matters: the restarted game differs AT or
 * BEFORE the restart point, or its event count falls (a save that dropped something).
 */
export type RestartVerdict = "identical" | "continues-differently" | "state-lost";
export function restartVerdict(point: number, diff: Difference | null, restartTrace: readonly TraceRow[]): RestartVerdict {
  const before = restartTrace[point]?.ev ?? 0;
  for (let i = point + 1; i < restartTrace.length; i++) if (restartTrace[i]!.ev < before) return "state-lost";
  if (!diff) return "identical";
  return diff.at <= point ? "state-lost" : "continues-differently";
}
