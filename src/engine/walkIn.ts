/**
 * ORW-473 (Kevin with Ryne, 2026-11-15: "That should be dynamic based on character sheets involved"): the player walks into a room where two houseguests are in a private talk. Each one's reaction is chosen from THEIR OWN
 * sheet, not one rule for everyone: how candid their archetype and style make them, how they feel about the player and about the one they are talking to; never the kind of talk. Pure and deterministic (the caller
 * supplies a small seeded jitter): no rng, no Vault, and the result never carries what the talk was about.
 */
import { ACTIONS as HOUSE_LIFE_ACTIONS, type ActionKind } from "./houseLife";

import { clamp01 } from "../domain/num";

/** A private talk can be walked in on only while it is recent in game time: the hour it happened in or the one after (two game hours at most); after that the pair has moved on to something else. */
export const WALK_IN_MAX_HOURS = 2;
/** How many already-walked-in talks are remembered (bounded). */
export const WALK_IN_DONE_CAP = 8;

export type WalkInReaction = "goes-quiet" | "carries-on-guarded" | "moves-the-talk" | "pulls-the-player-in";
export const WALK_IN_REACTIONS: readonly WalkInReaction[] = ["goes-quiet", "carries-on-guarded", "moves-the-talk", "pulls-the-player-in"];

export interface WalkInSheet {
  /** 0..1, from the archetype and strategy style (the same candor the mood-cause telling uses). */
  candor: number;
  /** How this houseguest feels about the PLAYER, 0..1. */
  affinityToPlayer: number;
  /** How this houseguest feels about the one they are talking to, 0..1. */
  affinityToOther: number;
}


/** The action families that are a private strategy talk (the player's walking in matters); a cook-out or a nap is not. */
const PRIVATE_FAMILIES: ReadonlySet<string> = new Set(["alliances", "attack"]);
/** Is this house-life action a private talk between two people? (Spoken, with a partner, and strategic.) */
export function isPrivateTalk(action: string): boolean {
  const spec = (HOUSE_LIFE_ACTIONS as Record<string, { family: string; speech: boolean; partners: { min: number } } | undefined>)[action as ActionKind];
  return spec !== undefined && spec.speech && spec.partners.min >= 1 && (PRIVATE_FAMILIES.has(spec.family) || action === "gossip");
}

/** Ryne 2026-11-17 (b): how the narrator is told to voice a slip: a manner only, from the scene facts, never what the talk was about. A fixed engine instruction, not talk content. */
export const WALK_IN_SLIP_NOTE = "tried to play it off and gave themselves away: voice how, in their own manner and from what the scene shows; never say what the talk was about";
/** Ryne 2026-11-17 (option b): an ordinary spoken talk between two people (a comfort, a debrief, a flirt, a story) is walked in on too, at this seeded rate, so a walk-in alone never proves a strategic talk. */
export const WALK_IN_ORDINARY_RATE = 0.5;
/** Is this house-life action an ORDINARY private talk: spoken, with a partner, and not a strategic one? */
export function isOrdinaryTalk(action: string): boolean {
  const spec = (HOUSE_LIFE_ACTIONS as Record<string, { speech: boolean; partners: { min: number } } | undefined>)[action as ActionKind];
  return spec !== undefined && spec.speech && spec.partners.min >= 1 && !isPrivateTalk(action);
}
/**
 * Ryne 2026-11-17 (option b): "people can try to play it off but they also might give themselves away". When the talk WAS strategic, a houseguest who tries to play it off (anyone but the one who pulls the player in) may slip. The chance follows the
 * PERSON, never the kind of talk or a fixed tell: candor (a person who is open by nature is a poor liar: their archetype and style) and how tied up they are with the other (closeness), on a small floor. An innocent pair has nothing to hide, so it never slips.
 */
export function walkInSlipChance(s: WalkInSheet, reaction: WalkInReaction): number {
  if (reaction === "pulls-the-player-in") return 0;
  return Math.min(0.8, 0.05 + 0.45 * clamp01(s.candor) + 0.25 * clamp01(s.affinityToOther));
}

/**
 * The reaction with the highest score for THIS sheet. It depends only on the PEOPLE: the houseguest's candor, how they feel about the player and about the one they are talking to. It deliberately does NOT depend on
 * the kind of talk (an attack, an alliance check-in, gossip): the reaction reaches the player as a manner line, so a kind-dependent reaction would leak the hidden stakes statistically. The weights are plain and named so a
 * reaction is traceable to the sheet: one who likes the player and is candid pulls the player in; a candid one with some trust carries on in guarded terms; a secretive one wary of the player moves the talk; one who does
 * not warm to the player goes quiet. `jitter` (0..0.08, seeded) only separates near ties.
 */
export function walkInReaction(s: WalkInSheet, jitter = 0): WalkInReaction {
  const c = clamp01(s.candor), ap = clamp01(s.affinityToPlayer), ao = clamp01(s.affinityToOther);
  const scores: Record<WalkInReaction, number> = {
    "pulls-the-player-in": 1.0 * ap + 0.5 * c - 0.35,
    "carries-on-guarded": 0.6 * c + 0.3 * ap + 0.2 * ao,
    "moves-the-talk": 0.9 * (1 - c) * (1 - ao) + 0.3 * (1 - ap) - 0.05,
    "goes-quiet": 0.5 * (1 - ap) + 0.4 * (1 - c) * (1 - ao) + jitter,
  };
  let best: WalkInReaction = "goes-quiet";
  for (const k of WALK_IN_REACTIONS) if (scores[k] > scores[best]) best = k;
  return best;
}

/** What the narrator is told to voice for a reaction: the manner only, never the subject of the talk. */
export function walkInLine(reaction: WalkInReaction): string {
  switch (reaction) {
    case "goes-quiet": return "breaks off and goes quiet, changing the subject";
    case "carries-on-guarded": return "carries on, but in guarded terms that give nothing away";
    case "moves-the-talk": return "makes an excuse and moves the talk somewhere else";
    default: return "welcomes the player in and pulls them into the conversation";
  }
}
