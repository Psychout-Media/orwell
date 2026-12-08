/**
 * World first (ORW-1247, slice S5 / TC-2.6, TC-2.7): when may the engine take away the houseguest the player is talking to, and how is it shown?
 *
 * With the setting on, a conversation partner is never moved by a plain wander. The ONLY things that may take them out of the player's room are: a production call (a ceremony or competition gather, the Diary Room, a
 * scheduled event) and a routine of their own whose hard slot starts within the minutes being stepped. A routine pull is limited to one per game hour. Every pull is a visible departure with a public cue (the fixed
 * cue table in `roomEvents.ts`, keyed by the public kind, never by the private cause). Pure: no state, no rng, no I/O; the adapter owns the memory.
 */
import type { Room } from "../domain/house";
import { HOUSE_ADJACENCY, roomsBetween } from "../domain/house";
import { phaseForHour, WAKE_HOUR, DAY_END_HOUR, type TimeOfDay } from "./timeOfDay";

export const PARTNER_PULL = {
  /** At most one routine pull of the player's conversation partner per this many game minutes (a production call is never limited). */
  minMinutesBetweenPulls: 60,
  /** A routine counts as a HARD slot at or above this strength (the authored or floor routine the houseguest keeps most surely). */
  hardSlotStrength: 0.6,
  /** A scheduled production call this many game minutes away (or fewer) gives the optional pre-exit cue. */
  preExitMinutes: 5,
} as const;

/** The optional warning words when production's scheduled call is about to take the house (public, fixed; shown only for a partner in the player's room, never for a pull that was not scheduled). */
export const PRE_EXIT_CUE = "production is about to call the house" as const;

/** The clock hour (8..32, the engine's 24-hour model) of an absolute game minute. */
export function clockHourOfMinute(absMinute: number): number {
  const h = (absMinute / 60) % 24;
  return h < WAKE_HOUR ? h + 24 : h;
}
/** The day's band at an absolute game minute. */
export const bandAtMinute = (absMinute: number): TimeOfDay => phaseForHour(Math.min(clockHourOfMinute(absMinute), DAY_END_HOUR - 0.0001));

/** Does a time-of-day slot BEGIN inside the span of `minutes` that ends at `endAbsMinute`? (The band at the end is the slot and the band at the start was another.) */
export function slotStartsWithin(slot: TimeOfDay, endAbsMinute: number, minutes: number): boolean {
  if (!(minutes > 0)) return false;
  return bandAtMinute(endAbsMinute) === slot && bandAtMinute(endAbsMinute - minutes) !== slot;
}

/** May a routine pull of the partner happen now? Not within an hour of the last one (a production call never asks this). */
export function routinePullAllowed(lastPullAbsMinute: number | null | undefined, nowAbsMinute: number): boolean {
  return lastPullAbsMinute === null || lastPullAbsMinute === undefined || nowAbsMinute - lastPullAbsMinute >= PARTNER_PULL.minMinutesBetweenPulls;
}

/** One walk of the pull: the first room on the way to the routine's place (an adjacent place is the place itself). Undefined when they are there or there is no way. */
export function firstHopToward(from: Room, to: Room): Room | undefined {
  if (from === to) return undefined;
  if ((HOUSE_ADJACENCY.get(from) ?? []).includes(to)) return to;
  return roomsBetween(from, to)[0];
}

/** Should the pre-exit cue be offered? A scheduled call is due in more than 0 and at most `preExitMinutes` game minutes. */
export function preExitDue(minutesUntilScheduledCall: number | null | undefined): boolean {
  return minutesUntilScheduledCall !== null && minutesUntilScheduledCall !== undefined && minutesUntilScheduledCall > 0 && minutesUntilScheduledCall <= PARTNER_PULL.preExitMinutes;
}
