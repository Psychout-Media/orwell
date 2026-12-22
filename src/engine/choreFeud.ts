import { cleanRoutineWords, type Routine } from "./routines";
import { RELATIONSHIP_CONSTANTS, type EdgeSignals } from "./relationshipConstants";

/** ORW-48: what a pair's chore quarrel is about, and when it boils over. Pure data and keyed picks: no rng stream, no I/O, no Vault. */
export const CHORE_FEUD = {
  /** The quarrel that is heard through the house: the pair's third. Once per pair. */
  blowUpAt: 3,
  /** What someone who only heard it takes from it, as a share of a conflict between the two. */
  hearerShare: 0.25,
  /** ORW-1611: the spark a pair's boiling-over hands the 0091 trigger check, for each of the two (a betrayal scene is 1, a conflict scene 0.8). */
  blowUpSpark: 1,
  /**
   * ORW-1611 slice 2: the feud's step is read, not stored: the clashes on the subject plus the pair's own reads of each other. A read is sore below the sore line
   * (`soreLine`) and threatened above the threat a houseguest starts with; `readWeight` is how many clashes a full point of that is worth; the heat is held between
   * `heatFloor` and `heatCeiling`. The blow-up still never comes before the third clash (`feudBoilsOver`); a pair whose reads recovered can stay under it for good.
   */
  /** ORW-702: the affinity a read is sore BELOW, for the feud's heat: it stays 0.45 (the old house-life friction line) so the heat scale is what it was when ORW-1611 tuned it; the house-life line itself moved to the stranger baseline. */
  soreLine: 0.45,
  readWeight: 4,
  heatFloor: -2,
  heatCeiling: 6,
  /** ORW-1611 slice 2: the player seen taking one side of a feud: the other one's read of the player takes this share of a conflict. */
  sideShare: 0.5,
} as const;

/** The reads that make a feud's heat: each of the pair's read of the other. */
export type FeudRead = Pick<EdgeSignals, "affinity" | "threat">;

/**
 * ORW-1611 slice 2: a feud's step: the clashes on its subject (`n`) plus the heat of the pair's reads of each other (soreness below the friction line and threat above the calm start,
 * averaged over both directions). A pair that warms (the player calming it, or the house) has a lower step; one that sours, a higher one. Pure; never shown to anyone.
 */
export function feudStep(n: number, reads: readonly FeudRead[]): number {
  if (!reads.length) return n;
  const c = CHORE_FEUD;
  const sore = reads.reduce((acc, r) => acc + (c.soreLine - r.affinity) + (r.threat - RELATIONSHIP_CONSTANTS.baseline.threat), 0) / reads.length;
  return n + Math.max(c.heatFloor, Math.min(c.heatCeiling, c.readWeight * sore));
}

/**
 * ORW-1611 slice 2: the feud boils over at this clash: the third or later on its subject, its step at the top, and the pair's reads still sore (the heat, `step - n`, not below 0).
 * Review of #4334: with the step alone, the clash count outgrew the heat floor (from the fifth clash the step was at least 3 whatever the reads), so a pair whose reads recovered
 * boiled over anyway. Now a pair whose reads recovered holds off for good, as the constants promise.
 */
export function feudBoilsOver(n: number, step: number): boolean {
  return n >= CHORE_FEUD.blowUpAt && step >= CHORE_FEUD.blowUpAt && step - n >= 0;
}

/** ORW-1611 slice 2: the directions that take the holder's side against the other of the pair (stoking it); the rest calm it or leave it. */
export function takesSide(direction: string): boolean {
  return direction === "cooler" || direction === "less-trust" || direction === "more-threatened" || direction === "less-aligned";
}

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

/** What the pair's own record holds of an earlier real clash or slight between them: the kind the engine filed it under, and the room if it was in one. */
export interface PairHistory {
  kind: string;
  /** the clash event's id (ORW-1611 re-aim: a clash re-aims a feud once) */
  id?: string;
  place?: string;
}

/**
 * ORW-1611 (Coordinator ruling 12-14): a pair's quarrel is about what actually happened between the two, not a habit: their last real clash, slight or betrayal on record. The phrase is
 * written from that event's own facts (the kind the engine filed it under, its room), never a table. Only when the pair has no such history does the subject fall back to the pair's routines.
 */
export function historySubject(h: PairHistory): string {
  const kind = words(h.kind).trim() || "clash";
  return `the ${kind} they already had${h.place ? ` in the ${words(h.place)}` : ""}`;
}

/** ORW-1611 (re-aim ruling): a feud re-aimed by a later clash can still be voiced as having started with what it first was about. A fact to voice, not a script. */
export function withStartedWith(subject: string, startedWith: string | undefined): string {
  return startedWith && startedWith !== subject ? `${subject}, which started with ${startedWith}` : subject;
}
