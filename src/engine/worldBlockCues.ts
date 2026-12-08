/**
 * World first, slice S6 (ORW-1247): the public cue for each arrival and departure in the world block.
 *
 * A cue is chosen from a FIXED table by the kind of move (and, once slice S3 lands, its reason category); it is never free text from hidden state.
 * Until S3's table exists the neutral default stands. S3 replaces the body of `worldBlockCue` (this file only), so the block builder needs no edit.
 */
export type WorldBlockCueKind = "arrival" | "departure";
/** The reason category of a move (slice S1's `MoveCause.category`), when the caller knows it. */
export type WorldBlockCueCause = "routine-personality" | "scheme" | "scarcity" | "show-pacing" | "summoned" | "narrator";
/** One cue as a phrase: `one` follows a single name ("walks in"), `many` follows two or more ("walk in"). */
export interface WorldBlockCue { one: string; many: string }
export type WorldBlockCueFn = (kind: WorldBlockCueKind, cause?: WorldBlockCueCause) => WorldBlockCue;

const NEUTRAL: Readonly<Record<WorldBlockCueKind, WorldBlockCue>> = {
  arrival: { one: "walks in", many: "walk in" },
  departure: { one: "leaves", many: "leave" },
};

/** The neutral default. Takes no hidden input: the reason category is accepted so S3 can key its table on it, and ignored here. */
export const worldBlockCue: WorldBlockCueFn = (kind) => NEUTRAL[kind];

/** The plural of a cue phrase from the fixed table: its first word is a verb in the singular ("comes over to you" -> "come over to you", "is called to the den" -> "are called to the den"). */
export function pluralCue(cue: string): string {
  const [first = "", ...rest] = cue.split(" ");
  const verb = first === "is" ? "are" : first.endsWith("s") ? first.slice(0, -1) : first;
  return [verb, ...rest].join(" ");
}
