import type { EntityId } from "../domain/ids";
import type { VoiceProfile } from "../domain/voiceProfile";
import { GOSSIP_DRIFT } from "./gossipDriftConstants";
import { hashSeed } from "./characterFactory";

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

/** What a scene's own record needs for `heardTone` and `overheardGist`. */
export interface HeardScene { initiator: EntityId; type: string; content: string; witnessSet?: readonly EntityId[]; houseLife?: { action: string; about?: string } }

/*
 * ORW-1526 - WHAT carried through the wall: the other voice, and either a rough topic or one name, never both. Built from the engine's own record (never the line's text, so no label, reveal or hidden
 * element can ride along) and only from fixed clauses. Each topic covers several different intentions, so it never says why (ORW-579). Keyed on the seed and the scene: no game stream moves.
 */
const TOPIC_LADDER = ["other people", "the game", "votes"] as const;
type Topic = (typeof TOPIC_LADDER)[number];
const topics = (topic: Topic, kinds: readonly string[]): [string, Topic][] => kinds.map((k) => [k, topic]);
export const ACTION_TOPIC: ReadonlyMap<string, Topic> = new Map([
  ...topics("other people", ["gossip", "fish", "test-a-rumor", "plant", "leak", "drive-a-wedge", "frame"]),
  ...topics("the game", ["pitch", "recruit", "check-in", "confirm", "split-roles", "make-a-promise", "call-in-favor", "debrief"]),
  ...topics("votes", ["count-votes", "flip-a-vote", "lobby-for", "beg", "bargain", "campaign-against"]),
]);
const SOCIETY_TOPIC: ReadonlyMap<string, Topic> = new Map([["gossip", "other people"], ["alliance", "the game"], ["strategy", "the game"], ["betrayal", "the game"]]);

/** Loud, rambling, blunt talkers carry; flat, clipped, evasive ones do not. PUBLIC voice dials only. */
export const CATCH = {
  base: 0.5, door: 0.6, floor: 0.15, ceiling: 0.85, name: 0.4,
  energy: { flat: -0.2, even: -0.1, warm: 0, buzzy: 0.15, manic: 0.25 } as Record<string, number>,
  rhythm: { clipped: -0.05, staccato: -0.05, rambling: 0.15 } as Record<string, number>,
  directness: { evasive: -0.15, diplomatic: -0.05, blunt: 0.1 } as Record<string, number>,
} as const;

export function catchChance(d: { voice?: VoiceProfile | undefined; muffled: boolean }): number {
  const lean = d.voice ? (CATCH.energy[d.voice.energy] ?? 0) + (CATCH.rhythm[d.voice.rhythm] ?? 0) + (CATCH.directness[d.voice.directness] ?? 0) : 0;
  return Math.max(CATCH.floor, Math.min(CATCH.ceiling, CATCH.base + lean)) * (d.muffled ? CATCH.door : 1);
}

/** A keyed 0..1 roll. The extra mix matters: keys that differ only at the end hash close together. */
const unit = (key: string): number => {
  let h = hashSeed(key);
  h = Math.imul(h ^ (h >>> 16), 0x85ebca6b);
  h = Math.imul(h ^ (h >>> 13), 0xc2b2ae35);
  return ((h ^ (h >>> 16)) >>> 0) / 0x1_0000_0000;
};

/** The gist one listener takes from one scene, or undefined (a voice and no more). Ids in, ids out. */
export function overheardGist(e: HeardScene & { id: string }, d: { seed: number | string; voice?: VoiceProfile | undefined; muffled: boolean }): string | undefined {
  const roll = (aspect: string): number => unit(`${d.seed}:overheard-gist:${e.id}:${aspect}`);
  const chance = catchChance(d);
  const others = (e.witnessSet ?? []).filter((id) => id !== e.initiator);
  const parts: string[] = [];
  if (others.length > 0 && roll("voice") < chance) parts.push(`the other voice was ${others[Math.floor(roll("which") * others.length)]!}`);
  if (roll("detail") < chance) {
    const about = e.houseLife?.about;
    const topic = e.houseLife ? ACTION_TOPIC.get(e.houseLife.action) : SOCIETY_TOPIC.get(e.type);
    if (about !== undefined && about !== e.initiator && !others.includes(about) && roll("name") < CATCH.name) parts.push(`${about}'s name came up`);
    else if (topic) parts.push(`it sounded like talk about ${topic}`);
  }
  return parts.length ? parts.join("; ") : undefined;
}

/** A retelling of a gist. The first is faithful (as in `gossip.ts`); after that a teller may drop a piece, or move the topic one rung. Never adds a person. */
export function retellGist(gist: string, hops: number, key: string): string | undefined {
  if (hops < 2 || unit(`gist-drift:${key}`) >= GOSSIP_DRIFT.baseTypeDriftProb) return gist;
  const parts = gist.split("; ");
  const at = hashSeed(`gist-drift-part:${key}`) % parts.length;
  const rung = TOPIC_LADDER.findIndex((t) => parts[at] === `it sounded like talk about ${t}`);
  if (rung >= 0) {
    const step = rung === 0 ? 1 : rung === TOPIC_LADDER.length - 1 ? -1 : unit(`gist-drift-step:${key}`) < 0.5 ? -1 : 1;
    parts[at] = `it sounded like talk about ${TOPIC_LADDER[rung + step]!}`;
  } else parts.splice(at, 1);
  return parts.length ? parts.join("; ") : undefined;
}
