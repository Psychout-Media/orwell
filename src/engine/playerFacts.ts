import { clamp01 } from "../domain/num";
import { cunningOf } from "./houseMeeting";
import { LEAKY } from "./copresenceSpread";
import { REASONS } from "./agendaConstants";
import type { StrategyStyle } from "./characterFactory";
import type { InteractionType } from "./relationshipConstants";

/**
 * ORW-988 (Ryne 2026-12-06) - how the house comes to HOLD something about the player. PURE: no I/O, no rng handle (the caller supplies keyed rolls from its own side stream).
 * Three channels: what a houseguest takes in of the player's own talk (took part, saw it, overheard it), what the player confides about themself, and the casting interview's private answer
 * seeding one vague rumour. Who picks a thing up and who passes it on both come from the houseguest's own sheet. The Diary Room is no channel: nothing here is ever given Diary Room content.
 */
export const PLAYER_FACT_PREFIX = "player-fact:";
export const CASTING_RUMOR_ID = `${PLAYER_FACT_PREFIX}casting`;

export type PlayerFactChannel = "told" | "took-part" | "saw" | "overheard";

export const PLAYER_FACT = {
  /** The chance a houseguest keeps it as something about the player: a floor, plus this much per point of attentiveness. `told` (confided to them) is certain. */
  pickup: { "took-part": { base: 0.05, perAttention: 0.35 }, saw: { base: 0.2, perAttention: 0.5 }, overheard: { base: 0.35, perAttention: 0.5 } },
  confidence: { told: 0.9, "took-part": 0.8, saw: 0.7, overheard: 0.45, casting: 0.4 },
  /** A talk seen by a crowd is harder to take in: past this many onlookers each one's chance falls in proportion. */
  crowd: 3,
  /** Passing it on: a floor, their style's leakiness, how candid they are, less how much they like the player. */
  spread: { base: 0.05, perLeak: 0.6, perCandor: 0.35, perAffection: 0.7, min: 0.02, max: 0.95 },
  /** A scene's words kept for a confidence are bounded. */
  maxContent: 600,
  /** ORW-52: the player's own words kept with a confidence: one sentence, at most this many words. */
  phraseWords: 20,
  /** ORW-52 slice 2: a holder who heard the words second-hand may use them back at the player. Rare: a floor, plus how cunning they are, plus how little they like the player. A friendly holder still can (a warning). */
  echo: { base: 0.04, perCunning: 0.12, perDislike: 0.08, max: 0.3 },
} as const;

export interface PlayerFactSheet { archetype?: string; strategyStyle?: string; /** How much they like the player, 0..1. */ affinity: number }

/** The chance this houseguest takes it in. One who likes the player is less inclined to file away what the player did WITH them; `onlookers` is how many watched. */
export function pickupChance(channel: PlayerFactChannel, s: PlayerFactSheet, onlookers = 1): number {
  if (channel === "told") return 1;
  const p = PLAYER_FACT.pickup[channel];
  const chance = p.base + p.perAttention * cunningOf(s.archetype);
  if (channel === "saw") return clamp01(chance * Math.min(1, PLAYER_FACT.crowd / Math.max(1, onlookers)));
  return clamp01(channel === "took-part" ? chance * (1 - 0.6 * clamp01(s.affinity)) : chance);
}

/** The chance this holder is willing to pass a thing about the player on, when the house's trading would have them do it. */
export function spreadChance(s: PlayerFactSheet): number {
  const k = PLAYER_FACT.spread;
  const leak = LEAKY[s.strategyStyle as StrategyStyle] ?? 0.3;
  const candor = REASONS.candorByArchetype[s.archetype ?? ""] ?? 0.5;
  return Math.max(k.min, Math.min(k.max, k.base + k.perLeak * leak + k.perCandor * candor - k.perAffection * clamp01(s.affinity)));
}

/** The kinds of scene the player would rather keep quiet, as a vague gloss (never the scene's own words). A loud clash or ordinary bonding is no secret. */
const SCENE_GLOSS: Partial<Record<InteractionType, string>> = {
  alliance: "was quietly teaming up with",
  strategy: "was plotting something with",
  gossip: "was talking about people behind their backs with",
  betrayal: "was lining up to turn on someone with",
  showmance: "is more than friends with",
};

/** What a houseguest holds about a player scene: one lineage per kind of talk and company, so repeated talks add holders to ONE thing. Undefined for a kind that is no secret or a talk with nobody. */
export function sceneFact(kind: string, player: string, partners: ReadonlyArray<{ id: string; name: string }>): { factId: string; content: string } | undefined {
  const gloss = SCENE_GLOSS[kind as InteractionType];
  if (!gloss || partners.length === 0) return undefined;
  const sorted = [...partners].sort((a, b) => (a.id < b.id ? -1 : a.id > b.id ? 1 : 0));
  const names = sorted.map((p) => p.name);
  const company = names.length === 1 ? names[0]! : `${names.slice(0, -1).join(", ")} and ${names[names.length - 1]}`;
  return { factId: `${PLAYER_FACT_PREFIX}${kind}:${sorted.map((p) => p.id).join("+")}`, content: `${player} ${gloss} ${company}` };
}

/** The first rumour: that there is a private plan, never a word of it. */
export const castingRumor = (player: string): string => `word is ${player} came in here with a game plan they are not showing anyone`;

/** One houseguest hears the casting rumour first: a rumour starts with a talker, drawn from the caller's keyed roll (0..1). */
export function pickRumorHolder<T extends PlayerFactSheet & { id: string }>(houseguests: readonly T[], roll: number): T | undefined {
  return weightedPick(houseguests, roll, spreadChance);
}

/** Who a holder passes the rumour to: warmer ties are likelier. */
export function pickConfidant<T extends { id: string; closeness: number }>(others: readonly T[], roll: number): T | undefined {
  return weightedPick(others, roll, (o) => 0.1 + clamp01(o.closeness));
}

function weightedPick<T extends { id: string }>(from: readonly T[], roll: number, weight: (t: T) => number): T | undefined {
  const sorted = [...from].sort((a, b) => (a.id < b.id ? -1 : a.id > b.id ? 1 : 0));
  let left = clamp01(roll) * sorted.reduce((t, h) => t + weight(h), 0);
  for (const h of sorted) { left -= weight(h); if (left <= 0) return h; }
  return sorted[sorted.length - 1];
}

/**
 * ORW-52 - the player's OWN words for a confidence, kept verbatim (never generated or paraphrased). The shortest sentence of `text` that names one of `names` (the player, the confidant, any other houseguest), each
 * matched as a whole word. A line is kept only if it is worth quoting: when no sentence names anyone ("Okay. Sure.") NO phrase is kept and the fact spreads as the paraphrased scene, as before. Bounded to
 * `PLAYER_FACT.phraseWords` words: a longer sentence is cut on a word boundary (a prefix of the typed words). Undefined for an empty message.
 */
export function keptPhrase(text: string, names: readonly string[]): string | undefined {
  const sentences = String(text ?? "").split(/(?<=[.!?])\s+|\n+/).map((s) => s.trim()).filter((s) => /\S/.test(s));
  if (sentences.length === 0) return undefined;
  const esc = (n: string): string => n.replace(/[.*+?^${}()|[\]\\]/g, "\\$&");
  const wanted = [...new Set(names.map((n) => n.trim()).filter((n) => n.length > 0))].map((n) => new RegExp(`(?<![\\p{L}\\p{N}])${esc(n)}(?![\\p{L}\\p{N}])`, "iu"));
  const naming = sentences.filter((s) => wanted.some((re) => re.test(s)));
  if (naming.length === 0) return undefined;
  const chosen = naming.reduce((a, b) => (b.length < a.length ? b : a));
  const words = [...chosen.matchAll(/\S+/g)];
  if (words.length <= PLAYER_FACT.phraseWords) return chosen;
  const last = words[PLAYER_FACT.phraseWords - 1]!;
  return chosen.slice(0, last.index! + last[0].length);
}

/** ORW-52 slice 2: the chance, on one off-screen tick, that this second-hand holder picks the player's own words to use back at them. Keyed rolls elsewhere; this is only the bar. */
export function echoChance(s: PlayerFactSheet): number {
  const k = PLAYER_FACT.echo;
  return Math.max(0, Math.min(k.max, k.base + k.perCunning * cunningOf(s.archetype) + k.perDislike * (1 - clamp01(s.affinity))));
}
