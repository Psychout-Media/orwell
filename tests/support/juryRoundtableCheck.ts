import { roundtableNudges } from "../../src/engine/liveSeason";
import { JURY_HOUSE } from "../../src/engine/juryHouseConstants";

/** ORW-1609 (review of #4335): the exact roundtable check shared by the unit test and the BDD steps. A jury-vote WHY as the season records it. */
export type Why = { kind: string; by: string; options: Array<{ option: string; terms: Array<[string, number]>; total?: number }> };
export type Rel = { peek(a: string, b: string): { affinity: number } };

/** The four pre-talk lean parts of a jury-vote WHY (the vote's own terms, before the roundtable). */
const LEAN = new Set(["bond-manner-reliability", "game-respect", "memory", "grudge"]);
/** Each NPC juror's roundtable part toward the first finalist, rebuilt from the recorded WHYs: half of `pull` x the mean pre-talk margin of the jurors they talk to, capped. */
export function expectedRoundtable(whys: Why[], finalists: readonly string[], rel: Rel): Map<string, number> {
  const lean = (w: Why, fin: string): number => (w.options.find((o) => o.option === fin)?.terms ?? []).filter(([n]) => LEAN.has(n)).reduce((a, [, v]) => a + v, 0);
  const margin = new Map(whys.map((w) => [w.by, lean(w, finalists[0]!) - lean(w, finalists[1]!)] as const));
  const talks = (a: string, b: string): boolean => Math.max(rel.peek(a, b).affinity, rel.peek(b, a).affinity) > JURY_HOUSE.affinityEdge;
  const shifts = roundtableNudges(whys.map((w) => w.by), (j) => margin.get(j)!, talks);
  return new Map(whys.map((w) => [w.by, (shifts.get(w.by) ?? 0) * 0.5] as const));
}
