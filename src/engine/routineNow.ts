import type { EntityId } from "../domain/ids";
import type { Routine } from "./routines";
import { neutralizeForPrompt } from "./castingIntake";

/** ORW-1251: at most this many "doing now" lines a turn, and each line's words are cut to this length (the whole section stays near 600 characters). */
export const DOING_NOW_MAX_LINES = 4;
const DOING_NOW_WORDS = 110;

/**
 * ORW-1251: what each houseguest WITH the player is doing right now, from the routine the ENGINE picked for them now (`routineNow`), if it is an AUTHORED one for this part of day in this room (its action's plain label).
 * Public behaviour only: reads nothing but slot, place and action of a routine. The authored gist is model-written from the whole profile with no public-only field, so it is never emitted (it could carry backstory, a secret or an agenda). Shortest first, capped.
 */
/** ORW-1285 (world first S7): one houseguest's "doing now" words, or undefined, by exactly the rule of `doingNowSection` (an authored routine for this part of day in this room). The world block carries it per person. */
export function doingNowOf(pick: (id: EntityId) => Routine | undefined, id: EntityId, room: string, part: string | undefined): string | undefined {
  if (!part) return undefined;
  const r = pick(id);
  if (!r || r.source !== "authored" || r.slot !== part || r.place !== room) return undefined;
  return neutralizeForPrompt(r.action.replace(/[-_]/g, " "), DOING_NOW_WORDS) || undefined;
}

export function doingNowSection(
  pick: (id: EntityId) => Routine | undefined,
  hereIds: readonly EntityId[],
  room: string,
  part: string | undefined,
  name: (id: EntityId) => string,
): string | undefined {
  if (!part) return undefined;
  const lines: string[] = [];
  for (const id of hereIds) {
    const what = doingNowOf(pick, id, room, part); // the engine's own pick of the routine that pulls now (`routineNow`: strength order, then the stress roll); a habit it says has slipped is never stated
    if (what) lines.push(`${neutralizeForPrompt(name(id), 60)}: ${what}`);
  }
  if (!lines.length) return undefined;
  const picked = lines.sort((a, b) => a.length - b.length).slice(0, DOING_NOW_MAX_LINES);
  return ["RIGHT NOW, what they are doing (public habits, as texture: weave in at most one or two, never read out as a list):", ...picked.map((l) => `  - ${l}`)].join("\n");
}
