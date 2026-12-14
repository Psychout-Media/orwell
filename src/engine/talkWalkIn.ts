/**
 * ORW-1523 (Ryne, 2026-12-06: "I think a house guest could walk in, but... whoever was a part of the private conversation, I think could easily... Do you mind coming back in 5-10 minutes?"). A private talk is not locked:
 * anyone may walk in, a nosy houseguest more often; either person in the talk can ask the one who walked in for some privacy, and that one decides from who they are and how they feel about the asker.
 * Pure: no state, no rng, no I/O. The caller supplies the sheet reads and a keyed jitter from a side stream; nothing here is ever shown to the player.
 */
import { clamp01 } from "../domain/num";
import { REASONS } from "./agendaConstants";

export const TALK_WALK_IN = {
  /** Game hours between one nosy houseguest's chances to drift in on a talk they notice (the clock, never a count of messages). */
  slotHours: 0.25,
  /** Game hours after a talk begins in which the house's own movement seats nobody beside the two (less than one message of game time). */
  arriveHours: 0.05,
  /** Game hours a houseguest who gave the talk some room stays away before they may come back. */
  backAfterHours: 0.5,
  /** The chance per slot: a floor anyone has, what nosiness adds (squared, so the nosy stand out), and what feeling threatened by the two adds. */
  driftFloor: 0.02,
  driftNosy: 0.4,
  driftThreat: 0.15,
  /** The width of the keyed jitter that separates near ties. */
  jitter: 0.08,
  /** The partner speaks up when their wish for privacy clears this. */
  partnerAsksAt: 0.3,
} as const;

/** How much each archetype wants to know what is going on (0..1). */
const NOSY_BY_ARCHETYPE: Readonly<Record<string, number>> = {
  "comp-beast": 0.25, mastermind: 0.85, "social-butterfly": 0.9, floater: 0.55, villain: 0.75, underdog: 0.4,
  flirt: 0.55, loyalist: 0.3, wildcard: 0.65, analyst: 0.8, hothead: 0.45, peacemaker: 0.2,
};
const NOSY_BY_STYLE: Readonly<Record<string, number>> = { aggressive: 0, social: 0.1, strategic: 0.1, "under-the-radar": 0.05, emotional: -0.05, loyal: -0.1 };

export function nosinessOf(archetype: string | undefined, strategyStyle: string | undefined): number {
  return clamp01((NOSY_BY_ARCHETYPE[archetype ?? ""] ?? 0.5) + (NOSY_BY_STYLE[strategyStyle ?? ""] ?? 0));
}

/** How openly this person acts (the same candor the mood-cause telling uses): a candid one stays and says so, a closed one pretends to go. */
export function candorOf(archetype: string | undefined, strategyStyle: string | undefined): number {
  return clamp01((REASONS.candorByArchetype[archetype ?? ""] ?? 0.5) + (REASONS.candorByStyle[strategyStyle ?? ""] ?? 0));
}

/** The chance, per time slot, that a houseguest who can notice the talk drifts into it. `threat` is the larger threat they feel from either of the two. */
export function talkDriftChance(nosiness: number, threat: number): number {
  const n = clamp01(nosiness);
  return TALK_WALK_IN.driftFloor + TALK_WALK_IN.driftNosy * n * n + TALK_WALK_IN.driftThreat * Math.max(0, clamp01(threat) - 0.5);
}

export interface PrivacySheet {
  nosiness: number;
  candor: number;
  /** How the one who walked in feels about the one asking them, 0..1. */
  affinityToAsker: number;
  /** How much of a threat they find the one asking, 0..1. */
  threatFromAsker: number;
}

/** `leaves`: gives them the room. `lingers`: stays and hears. `listens`: seems to go, and listens from next door. */
export type PrivacyAnswer = "leaves" | "lingers" | "listens";

export function privacyAnswer(s: PrivacySheet, jitter = 0): PrivacyAnswer {
  const n = clamp01(s.nosiness), c = clamp01(s.candor), a = clamp01(s.affinityToAsker), t = clamp01(s.threatFromAsker);
  const hostility = Math.max(0, 0.5 - a) * 2;
  const leaves = 0.75 + 0.4 * (a - 0.5) - 0.35 * n + jitter;
  const lingers = 0.1 + 0.45 * n * c + 0.7 * hostility + 0.2 * c;
  const listens = 0.1 + 0.85 * n * (1 - c) + 0.2 * t + 0.2 * hostility;
  if (leaves >= lingers && leaves >= listens) return "leaves";
  return lingers >= listens ? "lingers" : "listens";
}

/** Does the houseguest in the talk speak up themselves? A closed person, or one wary of who walked in, does; one who is open or likes them does not. */
export function partnerAsksForPrivacy(partner: { candor: number; affinityToWalkIn: number; affinityToPlayer: number }, jitter = 0): boolean {
  const wish = 0.6 * (1 - clamp01(partner.candor)) + 0.8 * (0.5 - clamp01(partner.affinityToWalkIn)) + 0.3 * (clamp01(partner.affinityToPlayer) - 0.5) + jitter;
  return wish > TALK_WALK_IN.partnerAsksAt;
}


/**
 * ORW-1535: an urgent want breaking into a private word (the one gap the walk-in left: a nosy houseguest could drift in, but nobody with business that could not wait). Rare by construction:
 * only a want with a deadline inside `withinHours` counts, only a bold houseguest does it (boldness squared, so the shy almost never), and only once per talk. Pure: the caller supplies the keyed jitter.
 */
export const BREAK_IN = { withinHours: 1.5, base: 0.5 } as const;
const BOLD_BY_ARCHETYPE: Readonly<Record<string, number>> = {
  hothead: 0.9, villain: 0.8, wildcard: 0.7, "social-butterfly": 0.65, mastermind: 0.6, "comp-beast": 0.55, flirt: 0.5, analyst: 0.4, underdog: 0.35, loyalist: 0.35, floater: 0.3, peacemaker: 0.2,
};
const BOLD_BY_STYLE: Readonly<Record<string, number>> = { aggressive: 0.15, social: 0.05, strategic: 0, "under-the-radar": -0.15, emotional: 0.05, loyal: -0.05 };
export function boldnessOf(archetype: string | undefined, strategyStyle: string | undefined): number {
  return clamp01((BOLD_BY_ARCHETYPE[archetype ?? ""] ?? 0.4) + (BOLD_BY_STYLE[strategyStyle ?? ""] ?? 0));
}
/** Does this houseguest break in on the private word? `hoursUntil` is the time to the thing they need the player for (null = no deadline: never); `roll` is a keyed draw in [0,1). */
export function breakInWill(boldness: number, hoursUntil: number | null, roll: number): boolean {
  if (hoursUntil === null || hoursUntil > BREAK_IN.withinHours) return false;
  const b = clamp01(boldness);
  return roll < BREAK_IN.base * b * b;
}

/**
 * ORW-1603 (ORW-1535 slice 2): a houseguest pulls the player's talk partner away ("can I borrow her a minute?"). The puller has a bond with the partner (an alliance or an open deal between them, or a strong liking)
 * and reads the talk as a threat to it (they find the player a threat, or do not trust them). Rare by the same means as a break-in: once per talk (the same `talkHold.brokeIn`), only the bold (boldness squared), one
 * keyed chance per quarter hour of game time. Pure: the caller supplies the reads and the keyed roll. Nothing here is shown to the player; the narrator is told only who asked whom, and later who went.
 */
export const PULL_AWAY = {
  /** The liking for the partner that counts as a bond on its own (an alliance or an open deal counts whatever the liking). */
  bondAffinity: 0.7,
  /** How much the puller must read the player as a danger to the bond (the larger of their threat read of the player and their distrust of the player). */
  worryAt: 0.55,
  /** The chance per quarter hour for the boldest houseguest who meets both; boldness squared scales it. */
  base: 0.2,
  /** What the player's objection, in their own words, adds to the partner's wish to stay (on the deal-consent willingness scale). */
  objection: 0.25,
  /** The puller's read of a partner who refused to come: trust and liking drop (a hidden fold, no number crosses). */
  refusedTrust: 0.06,
  refusedAffinity: 0.04,
} as const;

/** Does this houseguest come to take the partner away? `bonded`: allied with the partner, or liking them at `bondAffinity` or more. `worry`: their worry about the player, 0..1. `roll`: a keyed draw in [0,1). */
export function pullAwayWill(p: { bonded: boolean; worry: number; boldness: number }, roll: number): boolean {
  if (!p.bonded || clamp01(p.worry) < PULL_AWAY.worryAt) return false;
  const b = clamp01(p.boldness);
  return roll < PULL_AWAY.base * b * b;
}

/**
 * Does the partner go with the puller? From the partner's own reads of the two (the deal-consent willingness ORW-727b's private word uses, toward each of them): they go only when they lean to the puller more than
 * to the player, and the player's objection counts for the player. A tie stays. No jitter: a partner who leans to the player always stays.
 */
export function partnerGoesWith(p: { towardPlayer: number; towardPuller: number; objected: boolean }): boolean {
  return p.towardPuller > p.towardPlayer + (p.objected ? PULL_AWAY.objection : 0);
}

/**
 * ORW-1604 (Ryne, live play: in a mundane talk a walk-in simply joins; in a private strategy, deal or secret talk an ally can be drawn in, while a rival, an outsider or the one the talk is about gets "give us a minute").
 * What the houseguest in a private talk does when someone walks in, read from what the engine already holds: who is allied with whom, how the partner feels about them, whom the talk is about, and what the talk is.
 * Pure: no rng, no I/O, no model call. The reason never crosses to the player; only what the partner then did (drew them in, or asked for a minute) is told.
 */
/** ORW-1604: the recorded scene kinds that make a talk private by what it is (a deal or alliance pitch, a plan, a secret). The one set both the session (does a scene start a private talk) and `walkInTake` read. */
export const PRIVATE_TALK_TOPICS: ReadonlySet<string> = new Set<string>(["alliance", "strategy", "gossip"]);

export const WALK_IN_TAKE = {
  /** The recorded scene kinds that make a talk private by what it is about (`PRIVATE_TALK_TOPICS`). */
  privateTopics: PRIVATE_TALK_TOPICS,
  /** The partner finds the one who walked in a rival when their own threat read of them reaches this, */
  rivalThreat: 0.65,
  /** or their own affinity for them is this low. */
  rivalAffinity: 0.25,
} as const;

export interface WalkInRelation {
  /** The recorded kind of scene that made the talk private; absent when an ask made it private (read as a strategy talk). */
  topic?: string;
  /** The one who walked in is whom the talk is about (named by a recorded scene of it). */
  isTarget: boolean;
  /** Shares a named alliance or an open deal with the houseguest in the talk. */
  allyOfPartner: boolean;
  /** Shares a named alliance or an open deal with the player. */
  allyOfPlayer: boolean;
  /** The partner's own (hidden) read of them, and whether the partner is working against them (an active goal on them). */
  partnerThreat: number;
  partnerAffinity: number;
  partnerAgainst: boolean;
  /** In a named alliance that neither the partner nor the player is in, and that the partner knows of. */
  outsider: boolean;
}

/** `welcome`: drawn into the talk, nobody asks them to go. `deflect`: the partner asks them for a minute. `open`: nothing on record decides it; the partner's own wish does, as before (ORW-1523, `partnerAsksForPrivacy`). */
export type WalkInTake = "welcome" | "deflect" | "open";

export function walkInTake(r: WalkInRelation): WalkInTake {
  if (!WALK_IN_TAKE.privateTopics.has(r.topic ?? "strategy")) return "welcome"; // a mundane talk: a walk-in just joins
  if (r.isTarget) return "deflect"; // the one it is about does not get to hear it
  if (r.partnerAgainst) return "deflect"; // the partner is working to get them out (an active goal on them): even an ally of theirs is not pulled into a plan
  if (r.allyOfPartner) return "welcome"; // an ally is trusted with the talk even when the partner's feelings about them are mixed
  if (clamp01(r.partnerThreat) >= WALK_IN_TAKE.rivalThreat || clamp01(r.partnerAffinity) <= WALK_IN_TAKE.rivalAffinity) return "deflect"; // a rival
  if (r.allyOfPlayer) return "welcome";
  if (r.outsider) return "deflect";
  return "open";
}
