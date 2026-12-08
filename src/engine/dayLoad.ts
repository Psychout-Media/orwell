/**
 * ORW-821 (Ryne 2026-12-08): after a heavy day, THAT night winds down. A hidden load per houseguest, read from what happened to them today and scaled by who they are;
 * it leans their night toward easy company and nothing carries past the wake. Pure.
 */
export const DAY_LOAD = {
  fight: 0.2,
  onTheLine: 0.4, // on the block or holding the power at a ceremony
  inTheRoom: 0.15, // named in a ceremony otherwise
  scheme: 0.07,
  /** At or above this they are spent (the narrator is told, when they are with the player at night). */
  spentAt: 0.5,
  /** Chance per night hour, at full load, of choosing easy company. */
  windDownPull: 0.75,
} as const;

const WEARS: ReadonlySet<string> = new Set(["hothead", "mastermind", "villain", "wildcard", "analyst"]);
const SHRUGS: ReadonlySet<string> = new Set(["peacemaker", "floater", "social-butterfly", "comedian", "entertainer"]);

export function loadScale(archetype: string | undefined): number {
  return archetype !== undefined && WEARS.has(archetype) ? 1.25 : archetype !== undefined && SHRUGS.has(archetype) ? 0.75 : 1;
}
