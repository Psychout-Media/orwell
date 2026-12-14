import { cleanRoutineWords, type Routine } from "./routines";

/** ORW-48: what a pair's chore quarrel is about, and when it boils over. Pure data and keyed picks: no rng stream, no I/O, no Vault. */
export const CHORE_FEUD = {
  /** The quarrel that is heard through the house: the pair's third. Once per pair. */
  blowUpAt: 3,
  /** What someone who only heard it takes from it, as a share of a conflict between the two. */
  hearerShare: 0.25,
  /** ORW-1611: the spark a pair's boiling-over hands the 0091 trigger check, for each of the two (a betrayal scene is 1, a conflict scene 0.8). */
  blowUpSpark: 1,
} as const;

/** Where and when the clash happened (the first clash's own facts). */
export interface ChoreClash {
  place: string;
  timeOfDay: string;
}

const words = (s: string): string => s.replace(/-/g, " ");

/**
 * The houseguest's own words for one routine. The authored words only when `known` (ORW-1611 review: the player knows that routine, `knowsRoutine`; authored words can carry
 * backstory, so they are not the player's before then); otherwise the routine's own time, act and room (composed from the record, never from a list).
 */
export function routineWords(r: Routine, known = false): string {
  const said = known && r.gist ? cleanRoutineWords(r.gist) : ""; // cleaned at validation; again here for a routine saved before that
  return said ? `"${said}"` : `${words(r.slot)} ${words(r.action)} in the ${words(r.place)}`;
}

/**
 * The routine that put this houseguest at the clash: one kept in the clash's room ranks first, then one kept at its time of day; a keyed roll breaks the tie.
 * A set-aside routine never counts. Undefined when the houseguest has no routine on record.
 */
export function routineAtClash(routines: readonly Routine[], clash: ChoreClash, roll: (key: string) => number): Routine | undefined {
  const live = routines.filter((r) => r.retiredWeek === undefined);
  if (!live.length) return undefined;
  const rank = (r: Routine): number => (r.place === clash.place ? 2 : 0) + (r.slot === clash.timeOfDay ? 1 : 0);
  const top = Math.max(...live.map(rank));
  const pool = live.filter((r) => rank(r) === top).map((r) => ({ r, k: `${r.slot}:${r.place}:${r.action}:${r.gist ?? ""}` })).sort((a, b) => a.k.localeCompare(b.k));
  return pool[Math.min(pool.length - 1, Math.floor(roll(pool.map((x) => x.k).join("|")) * pool.length))]!.r;
}

/** Each side's routine behind the quarrel (undefined where a side has none on record). `roll` is the caller's keyed draw in [0, 1). */
export function feudPicks(sheets: readonly (readonly Routine[])[], clash: ChoreClash, roll: (key: string) => number): (Routine | undefined)[] {
  return sheets.map((rs, i) => routineAtClash(rs, clash, (k) => roll(`${i}:${k}`)));
}

/** The subject line from each side's routine words (none: the plain chores in the clash's room). */
export function subjectFromWords(parts: readonly string[], place: string): string {
  if (parts.length === 0) return `the chores in the ${words(place)}`;
  if (parts.length === 1) return `one's ${parts[0]}`;
  if (parts[0] === parts[1]) return `the ${parts[0]} they both keep`;
  return `one's ${parts[0]} against the other's ${parts[1]}`;
}

/**
 * ORW-1611 (the 11-17 no-short-lists rule): the subject of a pair's quarrel, written from the two people's own routine records and the clash's room. No table of objects.
 * `known(side, routine)` says whether the player knows that side's routine (only then are its authored words used; by default never).
 */
export function choreSubject(sheets: readonly (readonly Routine[])[], clash: ChoreClash, roll: (key: string) => number, known: (side: number, r: Routine) => boolean = () => false): string {
  const parts = feudPicks(sheets, clash, roll).flatMap((r, i) => (r ? [routineWords(r, known(i, r))] : []));
  return subjectFromWords(parts, clash.place);
}
