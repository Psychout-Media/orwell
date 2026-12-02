import type { EntityId } from "../domain/ids";
import type { TimeOfDay } from "./timeOfDay";
import { followsRoutine, knowsRoutine, type Routine } from "./routines";

/**
 * ORW-651 / spec 0209 (the build): the pure helpers that turn the foundation's routines into live house-life behaviour. No I/O, no rng (callers pass keyed rolls), no Vault
 * (a routine is engine-held; the player learns one only by seeing it). The composition of a routine from the character lives in `houseLife.ts` beside the action library.
 */
export const ROUTINE_LIFE = {
  /** Below this mood a houseguest is "low": their routines slip like they do on the block (the foundation's `stressedShare`). */
  stressedMood: 0.35,
} as const;

/** Routines slip when the game bites: on the block, or low. */
export const isStressed = (emotional: number, onTheBlock: boolean): boolean => onTheBlock || emotional < ROUTINE_LIFE.stressedMood;

/** A routine's stable key (its time, place and act): what a sighting is counted against. */
export const routineKey = (r: Pick<Routine, "slot" | "place" | "action">): string => `${r.slot}:${r.place}:${r.action}`;

/**
 * The one routine that pulls now: of those at this time of day, the strongest first, the first whose own keyed roll lands (`roll` is keyed per routine; never a shared draw).
 * ORW-960 (B2-8): an authored routine (from the backstory) leads a floor one at the same time; a list of one source only (every list before authored habits could land late) sorts as before.
 */
export function routineNow(rs: readonly Routine[], now: TimeOfDay, stressed: boolean, roll: (key: string) => number): Routine | undefined {
  const authored = (r: Routine): number => (r.source === "authored" ? 1 : 0);
  return rs.filter((r) => r.slot === now && r.retiredWeek === undefined).sort((a, b) => authored(b) - authored(a) || b.strength - a.strength || routineKey(a).localeCompare(routineKey(b))).find((r) => followsRoutine(r, now, stressed, roll(routineKey(r))));
}

/** Days an onlooker has seen each houseguest keep each routine (hidden, engine-only): the PLAYER's in `live.routineSightings`, each NPC's in `live.npcRoutineSightings[onlooker]`. Monotonic: days are only ever added. */
export type RoutineSightings = Record<EntityId, Record<string, number[]>>;

/** Count a sighting on `day`; `learned` is true exactly when this sighting brings the distinct days to the learning threshold. */
export function noteSighting(store: RoutineSightings, holder: EntityId, key: string, day: number): { days: number; learned: boolean } {
  const byKey = (store[holder] ??= {});
  const days = (byKey[key] ??= []);
  if (days.includes(day)) return { days: days.length, learned: false };
  days.push(day);
  return { days: days.length, learned: knowsRoutine(days.length) && !knowsRoutine(days.length - 1) };
}

/** Add routines for houseguests that have none yet; an existing houseguest's routines are never replaced or thinned (non-degradation). */
export function addRoutines(store: Record<EntityId, Routine[]>, id: EntityId, rs: readonly Routine[]): Routine[] {
  return (store[id] ??= [...rs]);
}

/**
 * ORW-960 (B2-8): routines were written once, at a houseguest's first house-life hour, so habits the cast-authoring pass wrote LATER never became routines. When authored
 * routines arrive for a houseguest who has only floor ones, they are added (each new time-place-act once); the floor ones stay (non-degradation: never replaced or thinned,
 * and what onlookers already learned of them stays true), and the authored ones lead at their time (`routineNow`). Once a houseguest has authored routines this is a no-op.
 */
export function mergeAuthoredRoutines(store: Record<EntityId, Routine[]>, id: EntityId, authored: readonly Routine[]): Routine[] {
  const have = store[id];
  if (!have) return addRoutines(store, id, authored);
  if (have.some((r) => r.source === "authored")) return have;
  for (const r of authored) if (r.source === "authored" && !have.some((x) => routineKey(x) === routineKey(r))) have.push(r);
  return have;
}

/** ORW-980: routines change as the houseguest changes. A change is ADDITIVE (non-degradation): the old row stays, flagged `retiredWeek`, and the new one is a new row (`sinceWeek`). */
export const ROUTINE_CHANGE = {
  /** A houseguest changes at most this many times in a season (a stable person, not a weathervane). */
  perSeason: 2,
} as const;

/** The routines that still pull (a set-aside one is history). */
export const activeRoutines = (rs: readonly Routine[]): Routine[] => rs.filter((r) => r.retiredWeek === undefined);

/**
 * ORW-980: one change for a houseguest the season has just shaken (`week`): one active routine is set aside and one is taken up in its place, from `replace(gone, takenActs)`
 * (the same act kept somewhere or sometime else, or a new act; the caller composes it with its own keyed rolls). Which one goes: a routine kept with a regular first (the person
 * they kept it with is the likeliest loss), then the keyed roll `roll(key)`. Returns the two rows, or undefined when nothing changed: already changed this week, the season's
 * changes used, fewer than two active routines (nothing to spare), or nothing to take up. Never removes a row and never rewrites one beyond the retired flag.
 */
export function changeRoutines(rs: Routine[], week: number, roll: (key: string) => number, replace: (gone: Routine, takenActs: ReadonlySet<string>) => Routine | undefined): { gone: Routine; taken: Routine } | undefined {
  const weeks = new Set(rs.filter((r) => r.retiredWeek !== undefined).map((r) => r.retiredWeek));
  if (weeks.has(week) || weeks.size >= ROUTINE_CHANGE.perSeason) return undefined;
  const live = activeRoutines(rs);
  if (live.length < 2) return undefined;
  const regular = (r: Routine): number => (r.company === "a-regular" ? 1 : 0);
  const gone = [...live].sort((a, b) => regular(b) - regular(a) || roll(`routine-retire:w${week}:${routineKey(b)}`) - roll(`routine-retire:w${week}:${routineKey(a)}`) || routineKey(a).localeCompare(routineKey(b)))[0]!;
  const fresh = replace(gone, new Set(rs.map((r) => r.action)));
  if (!fresh || rs.some((r) => r.retiredWeek === undefined && routineKey(r) === routineKey(fresh))) return undefined;
  gone.retiredWeek = week;
  const taken: Routine = { ...fresh, sinceWeek: week };
  rs.push(taken);
  return { gone, taken };
}
