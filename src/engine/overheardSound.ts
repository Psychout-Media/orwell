import type { EntityId } from "../domain/ids";

/**
 * 0070 / ORW-1526 - HOW an overheard off-screen scene SOUNDED. A model writes a small bank of nameless sound lines, one batch per TONE, before any scene needs them; the engine attaches one to a real overhear.
 * The Vault Wall holds by construction (the ORW-570 ruling's sealed-prompt pattern): the writer is asked for the SAME fixed tones whatever happened off screen, so a request carries no scene, person, room,
 * day or count; a line reaches a listener only on the fact an `overheard:` pathway made. The tone is no finer than what `overheardLine` already lets a listener take (ORW-579): a motive is never audible.
 */
export const HEARD_TONES = ["raised", "everyday", "tender", "hushed"] as const;
export type HeardTone = (typeof HEARD_TONES)[number];

export const SOUND = { wanted: 6, minLines: 3, minChars: 12, maxChars: 160 } as const;

export const TONE_BRIEF: Record<HeardTone, string> = {
  raised: "two people arguing",
  everyday: "two people passing time together over something ordinary",
  tender: "two people being soft and close with each other",
  hushed: "two people talking very low, not wanting to be heard",
};

export type SoundBank = Partial<Record<HeardTone, string[]>>;

export function isHeardTone(t: unknown): t is HeardTone {
  return (HEARD_TONES as readonly unknown[]).includes(t);
}

// A sound line says how it sounded, never what was said or why.
const GAME_WORDS = /\b(alliance\w*|ally|allies|vot(?:e|es|ed|ing)|veto\w*|nominat\w*|evict\w*|hoh|jury|juror\w*|pitch\w*|betray\w*|plot\w*|schem\w*|deals?|target\w*|backstab\w*|strateg\w*|promis\w*|secrets?|block|final (?:two|three))\b/i;
const PLACES = /\b(kitchen|bedroom|bathroom|backyard|living room|lounge|hallway|pantry|storage room|pool|hammock|diary room)\b/i;

/** The engine's own screen on a written line: no names, ids, digits, quoted words, rooms or game talk. `names` = every person in the season. */
export function validSoundLine(line: string, names: readonly string[]): boolean {
  if (line.length < SOUND.minChars || line.length > SOUND.maxChars) return false;
  if (/[\d"“”«»:]/.test(line) || GAME_WORDS.test(line) || PLACES.test(line)) return false;
  // Any capitalised word that does not open a sentence reads as a name (invented ones included).
  if (/[^.!?\s]\s+(?!I\b)\p{Lu}/u.test(line)) return false;
  const words = new Set(line.toLowerCase().split(/[^\p{L}]+/u));
  return !names.some((n) => n.toLowerCase().split(/[^\p{L}]+/u).some((part) => part.length > 1 && part !== "the" && words.has(part)));
}

/** What a scene's own record needs for `heardTone`. */
export interface HeardScene { initiator: EntityId; type: string; content: string; houseLife?: { action: string } }
