import type { Room } from "../domain/house";
import type { HeardTone } from "./overheardSound";

/**
 * ORW-1320 (TC-6.3): what the player can HEAR happening next door, as a short noticeable item for the world block.
 *
 * A cue is only a room and a tone word (`heardTone`, the same public reading a wall already allows an overhearer). It carries no speaker, no content, no topic and no reason, so a scene's words and its
 * hidden motive can never ride along. A voice the player cannot place is never named. Only a clash and ordinary talk carry through a wall: low voices and tender talk make no item, so the block never hints
 * that a quiet scheme is going on.
 */
export interface EarshotCue { room: Room; tone: HeardTone }

export const EARSHOT_MAX_ITEMS = 3;
/** The world block's earshot line: this prefix, then the items joined by the separator, then a full stop. */
export const EARSHOT_LINE_PREFIX = "Within earshot (noticeable, not required): ";
export const EARSHOT_ITEM_SEPARATOR = "; ";

const SOUND_OF: Partial<Record<HeardTone, string>> = {
  raised: "raised voices",
  everyday: "easy talk and the odd laugh",
};

/** The tone has an item at all. */
export const isAudible = (tone: HeardTone): boolean => SOUND_OF[tone] !== undefined;

/** Loudest first (a clash before talk), one item per room, at most `EARSHOT_MAX_ITEMS`; `roomName` turns a room into the player's own name for it. */
export function earshotItems(cues: readonly EarshotCue[], roomName: (r: Room) => string): string[] {
  const rank = (t: HeardTone): number => (t === "raised" ? 0 : 1);
  const seen = new Set<Room>();
  const out: string[] = [];
  for (const c of [...cues].filter((x) => isAudible(x.tone)).sort((a, b) => rank(a.tone) - rank(b.tone))) {
    if (seen.has(c.room)) continue;
    seen.add(c.room);
    out.push(`${SOUND_OF[c.tone]} from ${roomName(c.room)}`);
    if (out.length >= EARSHOT_MAX_ITEMS) break;
  }
  return out;
}
