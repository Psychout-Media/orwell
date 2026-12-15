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

/**
 * ORW-1282 (TC-2.5): the most of a game day's wander moves each category may take. Only the two that can wait are bounded: routine and personality is the rest of the share, and production and the player's own call are never held.
 * Measured over three played games, scheming took 48-57% of the wander moves and free-spot moves under 2%, so these bind only when a day runs away with one reason.
 */
export const MOVE_SHARE_BOUNDS: Readonly<Partial<Record<MoveCategory, number>>> = { scheme: 0.65, scarcity: 0.25 };
/** The bound says nothing until the day has this many wander moves. */
export const MOVE_SHARE_MIN_SAMPLE = 20;
/** One game day's applied moves by category, and how many wanders the bound held. Counts only: no ids, no rooms, no times. */
export interface MoveDayTally { day: number; byCategory: Partial<Record<MoveCategory, number>>; held: number }
/** Would one more move of `category` carry it past its bound? The share is read over the wander categories alone, so a whole-house gather does not loosen it. */
export function overShareBound(byCategory: Partial<Record<MoveCategory, number>>, category: MoveCategory): boolean {
  const max = MOVE_SHARE_BOUNDS[category];
  if (max === undefined) return false;
  const total = (byCategory["routine-personality"] ?? 0) + (byCategory.scheme ?? 0) + (byCategory.scarcity ?? 0);
  return total >= MOVE_SHARE_MIN_SAMPLE && ((byCategory[category] ?? 0) + 1) / (total + 1) > max;
}

/** A room this crowded or more, left for one holding at most half as many, with no pull at work, reads as a free-spot move (category only: the player is never told). */
export const SCARCE_CROWD = 6;
/** The log is bounded: a played game keeps only the latest moves. */
export const ROOM_EVENTS_MAX = 64;

/**
 * What an onlooker could tell about a move. The cue is keyed by THIS, never by the hidden category, so two moves that look the same get the same words whatever the engine's reason (a scheme and a wander read alike).
 * In order of precedence: production called them or a ceremony gathers; the player called them this turn; they came to the player on their own; bed or getting up; a routine the house can see; anything else.
 */
export type PublicKind = "production" | "summoned" | "approach" | "bedtime" | "wake" | "routine" | "plain";
export const PUBLIC_KINDS: readonly PublicKind[] = ["production", "summoned", "approach", "bedtime", "wake", "routine", "plain"];

/** One row per public kind: the words when the destination is publicly in view (`{room}` is that room's public name) and when it is not. */
export const CUE_TABLE: Readonly<Record<PublicKind, { inView: string; unseen: string }>> = {
  production: { inView: "is called to {room}", unseen: "is called away by production" },
  summoned: { inView: "comes over when you call", unseen: "comes over when you call" },
  approach: { inView: "comes over to you", unseen: "comes over to you" },
  bedtime: { inView: "heads to bed", unseen: "heads to bed" },
  wake: { inView: "gets up", unseen: "gets up" },
  routine: { inView: "heads to {room}, as they do at this time of day", unseen: "heads out, as they do at this time of day" },
  plain: { inView: "heads to {room}", unseen: "heads out" },
};

/** The public words for a houseguest production sent away (a Diary Room call) who is back in the player's room: an arrival like any other, with this fixed cue. */
export const DIARY_RETURN_CUE = "comes back from the Diary Room";

/** The public words for a move. `to` is given ONLY when the player could see where the houseguest went; `refOf` renders a room's public name (themed or plain). */
export function cueFor(kind: PublicKind, to: Room | undefined, refOf: (r: Room) => string): string {
  const row = CUE_TABLE[kind];
  return to === undefined ? row.unseen : row.inView.replace("{room}", refOf(to));
}

/** Every cue the table can render this season (all rooms, in view or not): the closed set a recorded cue must belong to. */
export function renderableCues(themeId: string | undefined): Set<string> {
  const out = new Set<string>();
  for (const k of PUBLIC_KINDS) for (const to of [undefined, ...HOUSE_ROOMS]) out.add(cueFor(k, to, (r) => roomRef(r, themeId)));
  out.add(DIARY_RETURN_CUE);
  return out;
}

/** The public kind of an engine move by the call site that made it (a fixed list; an unknown source is plain). */
export function kindForSource(source: string): PublicKind {
  switch (source) {
    case "ceremony-gather": case "premiere-circle": case "tour": case "tour-hold": case "tour-arrival": return "production";
    case "approach": return "approach";
    case "bedtime": return "bedtime"; // a bedtime walk that waited for the settle
    case "summon": return "summoned"; // S9 (TC-2.10): the player called them and they came
    case "partner-routine": return "routine"; // S5: a conversation partner's routine slot starts: the house can see it is that time of day
    default: return "plain"; // a walk-out when the player walks in, and everything else, looks like any other move
  }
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

/** The (hidden, log-only) category of a houseguest's planned hour step that walks them somewhere. A goal, a court visit or being drawn to someone is scheming; a routine, a ritual or anything else is routine and personality. */
export function classifyPlan(p: { routine?: string; goalId?: string; drawn?: boolean; court?: boolean }): MoveCategory {
  return classifyMove({ pull: p.routine ? { routine: true } : p.goalId || p.drawn || p.court ? { scheme: true } : undefined });
}

/** One recorded move (memory-only, bounded). `category` is the engine's hidden reason (measurement only, never shown); `kind` is what an onlooker could tell; `cue` is always a render of `CUE_TABLE[kind]`. */
export interface RoomEvent { id: string; from: Room | undefined; to: Room; category: MoveCategory; kind: PublicKind; cue: string; atMinute: number; msg: string }
