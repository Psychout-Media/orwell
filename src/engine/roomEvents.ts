/**
 * World first (ORW-1247, slice S3 / TC-2.5): every engine move of a houseguest carries a REASON CATEGORY and a PUBLIC CUE.
 *
 * The category is a closed set (it is the same set as `MoveCause["category"]`). The cue is chosen from the fixed `CUE_TABLE` by the category and by whether the destination is publicly in view; it is never
 * composed from an agenda, a deal, a secret, a score or a source label, so nothing hidden can be expressed in it (the Vault wall in code, not in prompt wording). The only substitution is the destination's
 * room name, which is itself public, and only for categories whose cue may name a place. Pure: no state, no rng, no I/O.
 */
import type { Room } from "../domain/house";
import { HOUSE_ROOMS } from "../domain/house";
import type { MoveCause } from "../ports/GameSession";
import { roomRef } from "./roomLabels";

export type MoveCategory = MoveCause["category"];
export const MOVE_CATEGORIES: readonly MoveCategory[] = ["routine-personality", "scheme", "scarcity", "show-pacing", "summoned", "narrator"];
export const isMoveCategory = (c: unknown): c is MoveCategory => typeof c === "string" && (MOVE_CATEGORIES as readonly string[]).includes(c);

/** A room this crowded or more, left for a emptier one, reads as a free-spot move. */
export const SCARCE_CROWD = 4;
/** The log is bounded: a played game keeps only the latest moves. */
export const ROOM_EVENTS_MAX = 64;

/** One cue per category: the words when the destination is publicly in view (`{room}` is that room's public name) and the words when it is not. A category whose two entries are equal never names a place. */
export const CUE_TABLE: Readonly<Record<MoveCategory, { inView: string; unseen: string }>> = {
  "routine-personality": { inView: "heads for {room} as usual", unseen: "wanders off as usual" },
  scheme: { inView: "slips out", unseen: "slips out" }, // never a destination, never a target
  scarcity: { inView: "looks for somewhere quieter", unseen: "looks for somewhere quieter" },
  "show-pacing": { inView: "is called to {room}", unseen: "is called away by production" },
  summoned: { inView: "heads to {room} when called", unseen: "goes when called" },
  narrator: { inView: "moves as the scene goes", unseen: "moves as the scene goes" },
};

/** The public words for a move. `to` is given ONLY when the player could see where the houseguest went; `refOf` renders a room's public name (themed or plain). */
export function cueFor(category: MoveCategory, to: Room | undefined, refOf: (r: Room) => string): string {
  const row = CUE_TABLE[category];
  return to === undefined ? row.unseen : row.inView.replace("{room}", refOf(to));
}

/** Every cue the table can render this season (all rooms, in view or not): the closed set a recorded cue must belong to. */
export function renderableCues(themeId: string | undefined): Set<string> {
  const out = new Set<string>();
  for (const c of MOVE_CATEGORIES) for (const to of [undefined, ...HOUSE_ROOMS]) out.add(cueFor(c, to, (r) => roomRef(r, themeId)));
  return out;
}

/** What the winning pull of a move was, read off state already computed (no rng). */
export interface MoveReading { pull?: { scheme?: boolean; routine?: boolean }; crowded?: boolean; production?: boolean }
/** Production's call outranks an agenda pursuit, which outranks a routine, which outranks a free-spot move; a plain wander is personality. */
export function classifyMove(r: MoveReading): MoveCategory {
  if (r.production) return "show-pacing";
  if (r.pull?.scheme) return "scheme";
  if (r.pull?.routine) return "routine-personality";
  if (r.crowded) return "scarcity";
  return "routine-personality";
}

/** The category of a houseguest's planned hour step that walks them somewhere. A goal, a court visit or being drawn to someone is scheming; a routine, a ritual or anything else is routine and personality. */
export function classifyPlan(p: { routine?: string; goalId?: string; drawn?: boolean; court?: boolean }): MoveCategory {
  return classifyMove({ pull: p.routine ? { routine: true } : p.goalId || p.drawn || p.court ? { scheme: true } : undefined });
}

/** One recorded move (memory-only, bounded). `cue` is always a render of `CUE_TABLE`. */
export interface RoomEvent { id: string; from: Room | undefined; to: Room; category: MoveCategory; cue: string; atMinute: number; msg: string }
