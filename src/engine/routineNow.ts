import type { EntityId } from "../domain/ids";
import type { Routine } from "./routines";
import { neutralizeForPrompt } from "./castingIntake";

/** ORW-1251: at most this many "doing now" lines a turn, and each line's words are cut to this length (the whole section stays near 600 characters). */
export const DOING_NOW_MAX_LINES = 4;
const DOING_NOW_WORDS = 110;

/**
 * ORW-1251: what each houseguest WITH the player is doing right now, from their AUTHORED routine for this part of day in this room (its action's plain label).
 * Public behaviour only: reads nothing but slot, place and action of a routine. The authored gist is model-written from the whole profile with no public-only field, so it is never emitted (it could carry backstory, a secret or an agenda). Shortest first, capped.
 */
export function doingNowSection(
  routines: Readonly<Record<EntityId, readonly Routine[]>> | undefined,
  hereIds: readonly EntityId[],
  room: string,
  part: string | undefined,
  name: (id: EntityId) => string,
): string | undefined {
  if (!routines || !part) return undefined;
  const lines: string[] = [];
  for (const id of hereIds) {
    const r = (routines[id] ?? []).find((x) => x.source === "authored" && x.slot === part && x.place === room);
    if (!r) continue;
    const what = neutralizeForPrompt(r.action.replace(/[-_]/g, " "), DOING_NOW_WORDS);
    if (what) lines.push(`${neutralizeForPrompt(name(id), 60)}: ${what}`);
  }
  if (!lines.length) return undefined;
  const picked = lines.sort((a, b) => a.length - b.length).slice(0, DOING_NOW_MAX_LINES);
  return ["RIGHT NOW, what they are doing (public habits, as texture: weave in at most one or two, never read out as a list):", ...picked.map((l) => `  - ${l}`)].join("\n");
}
