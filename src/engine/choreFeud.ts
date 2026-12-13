import type { Routine } from "./routines";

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
 * The houseguest's own words for one routine: the authored words when the model wrote them from the backstory, else the routine's own time, act and room
 * (composed from the record, never from a list).
 */
export function routineWords(r: Routine): string {
  const said = r.gist?.replace(/[\u0000-\u001f\u007f]+/g, " ").replace(/\s+/g, " ").trim(); // model-authored words: control characters flattened before they reach a feud line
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

/**
 * ORW-1611 (the 11-17 no-short-lists rule): the subject of a pair's quarrel, written from the two people's own routine records (their authored words, or the
 * time, act and room of the routine) and the clash's room. No table of objects. `sheets` is each of the pair's routines; `roll` is the caller's keyed draw in [0, 1).
 * With no routine behind either, the subject is the plain chores in the clash's room.
 */
export function choreSubject(sheets: readonly (readonly Routine[])[], clash: ChoreClash, roll: (key: string) => number): string {
  const parts = sheets.map((rs, i) => routineAtClash(rs, clash, (k) => roll(`${i}:${k}`))).filter((r): r is Routine => r !== undefined).map(routineWords);
  if (parts.length === 0) return `the chores in the ${words(clash.place)}`;
  if (parts.length === 1) return `one's ${parts[0]}`;
  if (parts[0] === parts[1]) return `the ${parts[0]} they both keep`;
  return `one's ${parts[0]} against the other's ${parts[1]}`;
}
